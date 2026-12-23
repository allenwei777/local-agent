"""Aim 3 Step 4–6: checkpointed local material review tasks."""

from __future__ import annotations

import asyncio
import inspect
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.precheck_domains import DEFAULT_DOMAIN, get_domain
from app.precheck_engine import (
    PrecheckEngineError,
    build_draft,
    evaluate_rule_set,
    extract_raw_facts,
    parse_fact_output,
)
from app.precheck_material_service import PrecheckMaterialError, PrecheckMaterialService
from app.precheck_rule_service import PrecheckRuleSetError, PrecheckRuleSetService
from app.store.precheck_reviews import PrecheckReviewRepository

MAX_RAW_OUTPUT_CHARS = 20000
INTERRUPTED_MESSAGE = "服务重启或执行中断，可点击重试从未完成步骤继续"


class PrecheckReviewError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PrecheckReviewService:
    def __init__(self, repo: PrecheckReviewRepository, rule_sets: PrecheckRuleSetService,
                 materials: PrecheckMaterialService, *, extractor=None, model: str = "",
                 url: str = "http://127.0.0.1:11434/api/chat", options: dict | None = None,
                 extract_timeout: float = 180.0, max_material_chars: int = 48000,
                 retention_days: int = 30):
        self.repo = repo
        self.rule_sets = rule_sets
        self.materials = materials
        self.model = model
        self.url = url
        self.options = options or {}
        self.extract_timeout = extract_timeout
        self.max_material_chars = max_material_chars
        self.retention_days = retention_days
        self._inflight: dict[str, dict] = {}
        self.extractor = extractor

    async def review(self, material_id: str, rule_set_id: str, version: str,
                     event: str, applicant: str) -> dict:
        try:
            material = self.materials.get_material(material_id)
        except PrecheckMaterialError as exc:
            raise PrecheckReviewError(exc.status, exc.code, exc.message) from exc
        try:
            rule_record = self.rule_sets.get_version(rule_set_id, version)
        except PrecheckRuleSetError as exc:
            raise PrecheckReviewError(exc.status, exc.code, exc.message, exc.detail) from exc
        pack = get_domain(rule_record["rule_set"].get("domain", DEFAULT_DOMAIN))
        if event not in pack.material_events:
            raise PrecheckReviewError(422, "invalid_input", "未知的材料事件或场景类型")
        if applicant not in pack.material_scopes:
            raise PrecheckReviewError(422, "invalid_input", "未知的人群类型")
        if material["total_chars"] > self.max_material_chars:
            raise PrecheckReviewError(
                422, "material_too_long",
                f"材料合计 {material['total_chars']} 字，超过当前预审上限 {self.max_material_chars} 字",
            )
        review_id = str(uuid4())
        now = _now()
        payload = {
            "review_id": review_id,
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "archived": False,
            "archived_at": None,
            "material_id": material_id,
            "rule_set_id": rule_set_id,
            "rule_set_version": version,
            "event": event,
            "applicant": applicant,
            "model": self.model,
            "steps": {
                "lookup": {"status": "succeeded", "attempts": 1},
                **{name: {"status": "pending", "attempts": 0}
                   for name in ("extract", "validate", "draft")},
            },
            "draft": None,
            "retry_count": 0,
        }
        self.repo.create(payload)
        claimed, reason = self.repo.claim_run(
            review_id, uuid4().hex, _now(), allowed_statuses=("pending",)
        )
        if claimed is None:
            raise PrecheckReviewError(500, "storage_error", "无法创建预审任务")
        result = await self._run_claimed(claimed)
        if result["status"] == "failed":
            self._raise_failed(result)
        return result

    async def retry(self, review_id: str) -> dict:
        claimed, reason = self.repo.claim_run(
            review_id, uuid4().hex, _now(), allowed_statuses=("pending", "failed", "cancelled")
        )
        if claimed is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        if reason == "already_running":
            raise PrecheckReviewError(409, "already_running", "任务正在执行，不能重复启动")
        if reason == "not_retryable":
            raise PrecheckReviewError(409, "not_retryable", "当前任务已有草稿或已完成，不需要重试")
        claimed["retry_count"] = claimed.get("retry_count", 0) + 1
        claimed["steps"]["lookup"] = {
            "status": "succeeded",
            "attempts": max(1, claimed["steps"].get("lookup", {}).get("attempts", 1)),
        }
        saved = self.repo.save(claimed, guard_not_cancelled=True)
        if saved is None:
            return self.get(review_id)
        return await self._run_claimed(saved)

    async def _run_claimed(self, payload: dict) -> dict:
        review_id = payload["review_id"]
        active = {"task": asyncio.current_task(), "token": payload.get("run_token")}
        self._inflight[review_id] = active
        try:
            try:
                material = self.materials.get_material(payload["material_id"])
            except PrecheckMaterialError as exc:
                payload["steps"]["lookup"] = {
                    "status": "failed",
                    "attempts": payload["steps"].get("lookup", {}).get("attempts", 1),
                    "error": "material_missing",
                }
                return self._finish_failed(payload, "material_missing", exc.message)
            try:
                rule_set = self.rule_sets.get_version(
                    payload["rule_set_id"], payload["rule_set_version"]
                )["rule_set"]
            except PrecheckRuleSetError as exc:
                payload["steps"]["lookup"] = {
                    "status": "failed",
                    "attempts": payload["steps"].get("lookup", {}).get("attempts", 1),
                    "error": "rule_missing",
                }
                return self._finish_failed(payload, "rule_missing", exc.message)
            pack = get_domain(rule_set.get("domain", DEFAULT_DOMAIN))
            if payload.get("steps", {}).get("lookup", {}).get("status") != "succeeded":
                payload["steps"]["lookup"] = {
                    "status": "succeeded",
                    "attempts": payload["steps"].get("lookup", {}).get("attempts", 0) + 1,
                }

            for name in ("extract", "validate", "draft"):
                step = payload["steps"][name]
                if self._step_is_complete(name, payload, step):
                    continue
                step["status"] = "running"
                step["attempts"] = step.get("attempts", 0) + 1
                step.pop("error", None)
                payload["status"] = "running"
                payload["updated_at"] = _now()
                if self._checkpoint(payload) is None:
                    return self._cancelled_snapshot(review_id)

                if name == "extract":
                    async def run_extractor():
                        if self.extractor is None:
                            return await extract_raw_facts(
                                material, model=self.model, url=self.url,
                                options=self.options, pack=pack,
                            )
                        try:
                            params = [
                                p for p in inspect.signature(self.extractor).parameters.values()
                                if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)
                            ]
                        except (TypeError, ValueError):
                            params = []
                        if len(params) >= 2:
                            return await self.extractor(material, pack)
                        return await self.extractor(material)
                    try:
                        raw = await asyncio.wait_for(run_extractor(), self.extract_timeout)
                    except asyncio.CancelledError:
                        raise
                    except (asyncio.TimeoutError, TimeoutError):
                        step.update(status="failed", error="timeout")
                        return self._finish_failed(payload, "timeout", "材料事实抽取超时，未生成草稿")
                    except Exception:
                        step.update(status="failed", error="model_error")
                        return self._finish_failed(payload, "model_error", "本地模型事实抽取失败，未生成草稿")
                    payload["raw_model_output"] = (raw or "")[:MAX_RAW_OUTPUT_CHARS]
                    try:
                        facts = parse_fact_output(raw or "", material, pack)
                    except PrecheckEngineError as exc:
                        step.update(status="failed", error=exc.code)
                        return self._finish_failed(
                            payload, "extraction_failed",
                            "模型事实输出未通过结构或材料引用校验",
                            validation=exc.as_dict(),
                        )
                    step.update(status="succeeded", output=facts)
                else:
                    try:
                        if name == "validate":
                            facts = payload["steps"].get("extract", {}).get("output")
                            if not isinstance(facts, list):
                                step.update(status="failed", error="step_failed")
                                return self._finish_failed(
                                    payload, "step_failed", "缺少已抽取的事实，无法校验",
                                    step_name="validate", step_error="step_failed",
                                )
                            evaluation = evaluate_rule_set(
                                rule_set, payload["event"], payload["applicant"], facts
                            )
                            step.update(status="succeeded", output=evaluation)
                        else:
                            facts = payload["steps"].get("extract", {}).get("output")
                            evaluation = payload["steps"].get("validate", {}).get("output")
                            if not isinstance(facts, list) or not isinstance(evaluation, dict):
                                step.update(status="failed", error="step_failed")
                                return self._finish_failed(
                                    payload, "step_failed", "缺少事实或规则判定，无法生成草稿",
                                    step_name="draft", step_error="step_failed",
                                )
                            draft = build_draft(
                                material=material, rule_set=rule_set, event=payload["event"],
                                applicant=payload["applicant"], facts=facts, evaluation=evaluation,
                            )
                            step.update(status="succeeded")
                            payload["draft"] = draft
                    except PrecheckEngineError:
                        raise
                    except Exception:
                        step.update(status="failed", error="step_failed")
                        return self._finish_failed(
                            payload, "step_failed", f"步骤 {name} 执行失败",
                            step_name=name, step_error="step_failed",
                        )

            payload["status"] = "draft_ready"
            payload.pop("error", None)
            payload["updated_at"] = _now()
            saved = self._checkpoint(payload)
            if saved is None:
                return self._cancelled_snapshot(review_id)
            return saved
        except asyncio.CancelledError:
            current = self.repo.get(review_id)
            if current and current["status"] == "cancelled":
                return current
            if current and current["status"] == "running":
                updated, _ = self.repo.mark_interrupted(review_id, _now(), INTERRUPTED_MESSAGE)
                if updated is not None:
                    current = updated
            raise
        finally:
            entry = self._inflight.get(review_id)
            if entry is active:
                self._inflight.pop(review_id, None)

    @staticmethod
    def _step_is_complete(name: str, payload: dict, step: dict) -> bool:
        if step.get("status") != "succeeded":
            return False
        if name == "extract":
            return isinstance(step.get("output"), list)
        if name == "validate":
            return isinstance(step.get("output"), dict)
        if name == "draft":
            draft = payload.get("draft")
            return isinstance(draft, dict) and bool(draft.get("draft_id"))
        return False

    def _checkpoint(self, payload: dict) -> dict | None:
        payload["updated_at"] = _now()
        return self.repo.save(payload, guard_not_cancelled=True)

    def _cancelled_snapshot(self, review_id: str) -> dict:
        current = self.repo.get(review_id)
        if current is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        return current

    def _finish_failed(self, payload: dict, code: str, message: str, *, step_name: str | None = None,
                       step_error: str | None = None, validation: dict | None = None) -> dict:
        payload["status"] = "failed"
        error = {"code": code, "message": message}
        if validation is not None:
            error["validation"] = validation
        payload["error"] = error
        if step_name:
            payload["steps"][step_name]["status"] = "failed"
            payload["steps"][step_name]["error"] = step_error or code
        payload["updated_at"] = _now()
        saved = self.repo.save(payload, guard_not_cancelled=True)
        if saved is None:
            return self._cancelled_snapshot(payload["review_id"])
        return saved

    @staticmethod
    def _raise_failed(payload: dict) -> None:
        error = payload.get("error") or {}
        code = error.get("code", "failed")
        message = error.get("message", "预审失败")
        status_map = {
            "timeout": 504, "model_error": 502, "extraction_failed": 502,
            "step_failed": 500, "interrupted": 500, "material_missing": 404,
            "rule_missing": 404, "storage_error": 500,
        }
        detail = {"review_id": payload["review_id"]}
        validation = error.get("validation")
        if isinstance(validation, dict):
            detail.update(validation)
        raise PrecheckReviewError(status_map.get(code, 502), code, message, detail)

    def _heal_orphan(self, payload: dict) -> dict:
        if payload.get("status") == "running" and payload["review_id"] not in self._inflight:
            updated, changed = self.repo.mark_interrupted(payload["review_id"], _now(), INTERRUPTED_MESSAGE)
            if changed and updated is not None:
                return updated
        return payload

    def recover_interrupted(self) -> int:
        count = 0
        for payload in self.repo.list_all():
            if payload.get("status") == "running" and payload["review_id"] not in self._inflight:
                _, changed = self.repo.mark_interrupted(payload["review_id"], _now(), INTERRUPTED_MESSAGE)
                if changed:
                    count += 1
        return count

    def get(self, review_id: str) -> dict:
        payload = self.repo.get(review_id)
        if payload is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        return self._heal_orphan(payload)

    def list(self, limit: int = 50, *, status: str | None = None,
             include_archived: bool = False, q: str | None = None,
             archived_only: bool = False) -> dict:
        rows = [self._heal_orphan(row) for row in self.repo.list_all()]
        if archived_only:
            rows = [row for row in rows if row.get("archived")]
        elif not include_archived:
            rows = [row for row in rows if not row.get("archived")]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        if q and q.strip():
            needle = q.strip().lower()
            rows = [row for row in rows if needle in self._search_text(row)]
        total = len(rows)
        return {"reviews": [self.repo._summary(row) for row in rows[:max(1, min(limit, 100))]],
                "total": total}

    @staticmethod
    def _search_text(payload: dict) -> str:
        parts = [str(payload.get(key, "")) for key in (
            "review_id", "material_id", "rule_set_id", "rule_set_version", "event", "applicant", "status"
        )]
        draft = payload.get("draft") or {}
        for item in draft.get("items", []):
            parts.extend([str(item.get("field", "")), str(item.get("status", "")), str(item.get("value", ""))])
        confirmation = payload.get("confirmation") or {}
        if confirmation:
            parts.append(str(confirmation.get("confirmed_at", "")))
        error = payload.get("error") or {}
        parts.extend([str(error.get("code", "")), str(error.get("message", ""))])
        return " ".join(parts).lower()

    def confirm(self, review_id: str, draft_id: str) -> dict:
        payload = self.get(review_id)
        if payload["status"] not in ("draft_ready", "completed"):
            raise PrecheckReviewError(409, "not_ready", "草稿尚未生成，不能确认")
        draft = payload.get("draft") or {}
        if draft.get("draft_id") != draft_id:
            raise PrecheckReviewError(409, "draft_mismatch", "草稿标识不匹配，请重新核对当前草稿")
        blocking = draft.get("blocking") or []
        if blocking:
            raise PrecheckReviewError(
                409, "blocking_fields",
                f"存在不能确认的字段：{'、'.join(blocking)}。请先核对依据，不能确认完成",
                {"fields": blocking},
            )
        if payload["status"] == "completed":
            return payload
        payload["confirmation"] = {"draft_id": draft_id, "confirmed_at": _now()}
        payload["status"] = "completed"
        payload["updated_at"] = _now()
        saved = self.repo.save(payload)
        if saved is None:
            raise PrecheckReviewError(409, "changed", "任务状态已变化，请重新读取")
        return saved

    def cancel(self, review_id: str) -> dict:
        payload, reason = self.repo.cancel(review_id, _now())
        if payload is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        if reason == "not_cancellable":
            raise PrecheckReviewError(409, "not_cancellable", "当前任务不能取消；已生成的草稿请归档或删除")
        active = self._inflight.get(review_id)
        if active and active.get("task") and not active["task"].done():
            active["task"].cancel()
        return payload

    def archive(self, review_id: str, archived: bool = True) -> dict:
        payload, reason = self.repo.archive(review_id, _now(), archived=archived)
        if payload is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        if reason == "running":
            raise PrecheckReviewError(409, "task_running", "任务正在执行，请先取消后再归档")
        return payload

    def delete(self, review_id: str) -> dict:
        payload, reason = self.repo.delete(review_id)
        if payload is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        if reason == "running":
            raise PrecheckReviewError(409, "task_running", "任务正在执行，请先取消后再删除")
        return {"deleted": True, "review_id": review_id}

    def cleanup(self, older_than_days: int | None = None, *, dry_run: bool = False) -> dict:
        days = self.retention_days if older_than_days is None else older_than_days
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        ids = self.repo.cleanup(cutoff, dry_run=dry_run)
        return {"dry_run": dry_run, "cutoff": cutoff,
                "matched": len(ids), "deleted": 0 if dry_run else len(ids),
                "review_ids": ids}

    def config(self) -> dict:
        return {
            "max_material_chars": self.max_material_chars,
            "model": self.model,
            "num_ctx": self.options.get("num_ctx"),
            "extract_timeout_seconds": self.extract_timeout,
            "retention_days": self.retention_days,
        }
