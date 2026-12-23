"""Aim 3 Step 4: local fact extraction + deterministic dual-evidence review."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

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

STEP_NAMES = ("lookup", "extract", "validate", "draft")
MAX_RAW_OUTPUT_CHARS = 20000


class PrecheckReviewError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PrecheckReviewService:
    def __init__(self, repo: PrecheckReviewRepository, rule_sets: PrecheckRuleSetService,
                 materials: PrecheckMaterialService, *, extractor=None, model: str = "",
                 url: str = "http://127.0.0.1:11434/api/chat", options: dict | None = None,
                 extract_timeout: float = 180.0, max_material_chars: int = 48000):
        self.repo = repo
        self.rule_sets = rule_sets
        self.materials = materials
        self.model = model
        self.url = url
        self.options = options or {}
        self.extract_timeout = extract_timeout
        self.max_material_chars = max_material_chars
        if extractor is None:
            async def default_extractor(material):
                return await extract_raw_facts(material, model=self.model, url=self.url,
                                               options=self.options)
            extractor = default_extractor
        self.extractor = extractor

    async def review(self, material_id: str, rule_set_id: str, version: str,
                     event: str, applicant: str) -> dict:
        if event not in {"campus", "community", "lecture"}:
            raise PrecheckReviewError(422, "invalid_input", "未知活动类型")
        if applicant not in {"student", "staff"}:
            raise PrecheckReviewError(422, "invalid_input", "未知报名人类型")
        try:
            material = self.materials.get_material(material_id)
        except PrecheckMaterialError as exc:
            raise PrecheckReviewError(exc.status, exc.code, exc.message) from exc
        try:
            rule_set_record = self.rule_sets.get_version(rule_set_id, version)
        except PrecheckRuleSetError as exc:
            raise PrecheckReviewError(exc.status, exc.code, exc.message, exc.detail) from exc
        if material["total_chars"] > self.max_material_chars:
            raise PrecheckReviewError(
                422, "material_too_long",
                f"材料合计 {material['total_chars']} 字，超过当前预审上限 {self.max_material_chars} 字",
            )
        rule_set = rule_set_record["rule_set"]
        review_id = str(uuid4())
        payload = {
            "review_id": review_id,
            "status": "running",
            "created_at": _now(),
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
        }
        self.repo.create(payload)

        payload["steps"]["extract"] = {"status": "running", "attempts": 1}
        self.repo.save(payload)
        try:
            raw = await asyncio.wait_for(self.extractor(material), self.extract_timeout)
        except asyncio.CancelledError:
            payload.update(status="failed", error={"code": "interrupted", "message": "执行被中断"})
            payload["steps"]["extract"] = {"status": "failed", "attempts": 1, "error": "interrupted"}
            self.repo.save(payload)
            raise
        except (asyncio.TimeoutError, TimeoutError):
            return self._fail(payload, 504, "timeout", "材料事实抽取超时，未生成草稿")
        except Exception:  # model/network errors must stay user-safe
            return self._fail(payload, 502, "model_error", "本地模型事实抽取失败，未生成草稿")

        payload["raw_model_output"] = (raw or "")[:MAX_RAW_OUTPUT_CHARS]
        try:
            facts = parse_fact_output(raw or "", material)
        except PrecheckEngineError as exc:
            payload["steps"]["extract"] = {"status": "failed", "attempts": 1, "error": exc.code}
            return self._fail(payload, 502, "extraction_failed",
                              "模型事实输出未通过结构或材料引用校验",
                              {"review_id": review_id, **exc.as_dict()})
        payload["steps"]["extract"] = {"status": "succeeded", "attempts": 1, "output": facts}
        payload["steps"]["validate"] = {"status": "succeeded", "attempts": 1}
        payload["steps"]["draft"] = {"status": "succeeded", "attempts": 1}
        evaluation = evaluate_rule_set(rule_set, event, applicant, facts)
        draft = build_draft(material=material, rule_set=rule_set, event=event,
                            applicant=applicant, facts=facts, evaluation=evaluation)
        payload.update(status="draft_ready", draft=draft)
        self.repo.save(payload)
        return payload

    def _fail(self, payload: dict, status: int, code: str, message: str, detail=None) -> None:
        payload.update(status="failed", error={"code": code, "message": message})
        if "steps" in payload:
            payload["steps"]["extract"] = {"status": "failed", "attempts": 1, "error": code}
        self.repo.save(payload)
        body_detail = {"review_id": payload["review_id"]}
        if detail:
            body_detail.update(detail)
        raise PrecheckReviewError(status, code, message, body_detail)

    def get(self, review_id: str) -> dict:
        payload = self.repo.get(review_id)
        if payload is None:
            raise PrecheckReviewError(404, "not_found", "没有找到这次材料预审")
        return payload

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
        self.repo.save(payload)
        return payload

    def list(self, limit: int = 50) -> dict:
        return {"reviews": self.repo.list_reviews(max(1, min(limit, 100)))}

    def config(self) -> dict:
        return {
            "max_material_chars": self.max_material_chars,
            "model": self.model,
            "num_ctx": self.options.get("num_ctx"),
            "extract_timeout_seconds": self.extract_timeout,
        }
