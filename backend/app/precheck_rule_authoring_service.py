"""Orchestrate conversational precheck rule authoring and explicit publication."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from app.precheck_contract import ContractError, check_rule_set
from app.precheck_domains import DEFAULT_DOMAIN, get_domain
from app.precheck_rule_authoring import (
    MAX_SOURCE_CHARS,
    converse,
    draft_digest,
    generate_rule_set,
)
from app.precheck_rule_service import PrecheckRuleSetError, PrecheckRuleSetService
from app.store.precheck_rule_authoring import RuleAuthoringRepository


class RuleAuthoringError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_text(value, name: str, limit: int = MAX_SOURCE_CHARS) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RuleAuthoringError(422, "invalid_input", f"{name}不能为空")
    if len(value) > limit:
        raise RuleAuthoringError(422, "invalid_input", f"{name}超过 {limit} 字符")
    return value


class PrecheckRuleAuthoringService:
    def __init__(self, repo: RuleAuthoringRepository, rule_sets: PrecheckRuleSetService,
                 *, responder=converse, extractor=generate_rule_set,
                 model: str = "qwen3:14b", url: str = "http://127.0.0.1:11434/api/chat",
                 options: dict | None = None, timeout: float = 180.0):
        self.repo = repo
        self.rule_sets = rule_sets
        self.responder = responder
        self.extractor = extractor
        self.model = model
        self.url = url
        self.options = options
        self.timeout = timeout

    def _next_version(self, rule_set_id: str) -> str:
        versions = self.rule_sets.list_versions(rule_set_id)["rule_sets"]
        used = {row["version"] for row in versions}
        if not used:
            return "1.0.0"
        index = len(versions)
        while f"1.0.{index}" in used:
            index += 1
        return f"1.0.{index}"

    def view(self, key: str) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        revisions = session["revisions"]
        latest = revisions[-1] if revisions else None
        publications = session["publications"]
        latest_version = self._next_version(session["rule_set_id"])
        latest_draft_sha = (
            draft_digest(latest["draft"])
            if latest and isinstance(latest.get("draft"), dict) else None
        )
        published = bool(
            latest and any(
                row["revision"] == latest["revision"] and row["draft_sha"] == latest_draft_sha
                for row in publications
            )
        )
        pack = get_domain(session.get("domain", DEFAULT_DOMAIN))
        session.update({
            "domain_config": pack.as_dict(),
            "latest_revision": latest["revision"] if latest else None,
            "latest_draft_sha": latest_draft_sha,
            "latest_ok": bool(latest and latest["ok"]),
            "needs_publish": bool(latest and latest["ok"] and not published),
            "latest_published": published,
            "next_version": latest_version,
            "latest_publication": publications[-1] if publications else None,
            "source_chars": len(session["source"]),
        })
        return session

    async def _reply(self, key: str) -> None:
        session = self.repo.session(key)
        pack = get_domain(session.get("domain", DEFAULT_DOMAIN)) if session else None
        history = [
            {"role": row["role"], "content": row["content"]}
            for row in (session["messages"] if session else [])
        ]
        try:
            content = await asyncio.wait_for(
                self.responder(history, model=self.model, url=self.url,
                               options=self.options, pack=pack),
                timeout=self.timeout,
            )
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty model reply")
        except asyncio.CancelledError:
            raise
        except Exception:
            self.repo.add_message(key, "assistant", "模型暂时无法回复。你的需求已保存，可以稍后继续对话或直接生成规则草稿。")
            self.repo.set_status(key, "chatting", error="model_error")
            return
        self.repo.add_message(key, "assistant", content.strip())

    async def create(self, message: str, domain: str = DEFAULT_DOMAIN) -> dict:
        try:
            pack = get_domain(domain)
        except ValueError as exc:
            raise RuleAuthoringError(422, "invalid_domain", "不支持的材料领域") from exc
        source = _require_text(message, "需求描述").strip()
        key = str(uuid4())
        rule_set_id = f"RS-AUTH-{uuid4().hex[:8].upper()}"
        first_line = next((line.strip() for line in source.splitlines() if line.strip()), "待整理规则集")
        title = first_line[:60]
        self.repo.create_session(key, rule_set_id, pack.key, source, title, self.model)
        self.repo.add_message(key, "user", source)
        await self._reply(key)
        return self.view(key)

    async def send_message(self, key: str, message: str) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        text = _require_text(message, "补充说明").strip()
        combined = f"{session['source'].rstrip()}\n{text}".strip()
        if len(combined) > MAX_SOURCE_CHARS:
            raise RuleAuthoringError(422, "invalid_input", f"需求原文超过 {MAX_SOURCE_CHARS} 字符")
        self.repo.add_message(key, "user", text)
        self.repo.touch_source(key, combined)
        await self._reply(key)
        return self.view(key)

    def update_source(self, key: str, source: str) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        text = _require_text(source, "需求原文").strip()
        if text == session["source"]:
            raise RuleAuthoringError(409, "unchanged", "需求原文没有变化")
        self.repo.touch_source(key, text)
        return self.view(key)

    async def generate(self, key: str) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        latest = session["revisions"][-1] if session["revisions"] else None
        revision = (latest["revision"] if latest else 0) + 1
        version = self._next_version(session["rule_set_id"])
        self.repo.set_status(key, "drafting", error=None)
        pack = get_domain(session.get("domain", DEFAULT_DOMAIN))
        try:
            outcome = await asyncio.wait_for(
                self.extractor(
                    session["source"],
                    rule_set_id=session["rule_set_id"],
                    version=version,
                    model=self.model,
                    url=self.url,
                    options=self.options,
                    pack=pack,
                ),
                timeout=self.timeout,
            )
        except asyncio.CancelledError:
            self.repo.set_status(key, "failed", error="interrupted")
            raise
        except (asyncio.TimeoutError, TimeoutError):
            outcome = {
                "ok": False, "draft": None, "contract": {"code": "timeout"},
                "raw": "", "error": "timeout", "model": self.model,
                "prompt_version": None, "elapsed_ms": int(self.timeout * 1000),
            }
        except Exception:
            outcome = {
                "ok": False, "draft": None, "contract": {"code": "model_error"},
                "raw": "", "error": "model_error", "model": self.model,
                "prompt_version": None, "elapsed_ms": 0,
            }
        extraction = {
            "model": outcome.get("model"),
            "prompt_version": outcome.get("prompt_version"),
            "elapsed_ms": outcome.get("elapsed_ms"),
            "error": outcome.get("error"),
            "normalization": outcome.get("normalization"),
            "raw": (outcome.get("raw") or "")[:20000],
        }
        if outcome.get("ok"):
            try:
                contract = check_rule_set(outcome["draft"])
            except ContractError as exc:
                outcome = {
                    **outcome,
                    "ok": False,
                    "error": exc.code,
                    "contract": exc.as_dict(),
                }
            else:
                outcome["contract"] = contract
        if outcome.get("ok"):
            self.repo.add_revision(
                key, revision, "model", outcome["draft"], outcome["contract"],
                extraction, latest["revision"] if latest else None, None, True,
            )
            title = outcome["draft"].get("title")
            if isinstance(title, str) and title.strip():
                self.repo.update_title(key, title.strip()[:200])
            self.repo.set_status(key, "draft", error=None)
        else:
            extraction["error"] = outcome.get("error") or extraction.get("error")
            self.repo.add_revision(
                key, revision, "model", outcome.get("draft"),
                outcome.get("contract") or extraction, extraction,
                latest["revision"] if latest else None, None, False,
            )
            self.repo.set_status(key, "failed", error=outcome.get("error") or "invalid_output")
        return self.view(key)

    def revise(self, key: str, base_revision: int, draft: dict, note: str | None) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        revisions = session["revisions"]
        if not revisions:
            raise RuleAuthoringError(409, "no_revision", "没有可修订的草稿")
        latest = revisions[-1]
        if base_revision != latest["revision"]:
            raise RuleAuthoringError(409, "stale_revision", "草稿已被更新，请基于最新修订再保存")
        if type(draft) is not dict:
            raise RuleAuthoringError(422, "invalid_draft", "修订必须是规则集对象")
        if draft.get("id") != session["rule_set_id"]:
            raise RuleAuthoringError(422, "invalid_draft", "不能修改规则集编号",
                                     {"path": "rule_set.id", "message": "规则集编号由系统维护"})
        if draft.get("source") != session["source"]:
            raise RuleAuthoringError(422, "invalid_draft", "不能修改需求原文",
                                     {"path": "rule_set.source", "message": "请先编辑需求原文并重新生成草稿"})
        if draft.get("domain") not in (None, session["domain"]):
            raise RuleAuthoringError(422, "invalid_draft", "不能修改材料领域",
                                     {"path": "rule_set.domain", "message": "领域在创建任务时固定"})
        normalized = dict(draft)
        normalized["domain"] = session["domain"]
        normalized["version"] = self._next_version(session["rule_set_id"])
        try:
            report = check_rule_set(normalized)
        except ContractError as exc:
            raise RuleAuthoringError(422, "invalid_draft", "修订未通过结构校验", exc.as_dict()) from exc
        revision = base_revision + 1
        self.repo.add_revision(
            key, revision, "human", normalized, report,
            {"note": note or "", "model": None}, base_revision, note, True,
        )
        title = normalized.get("title")
        if isinstance(title, str) and title.strip():
            self.repo.update_title(key, title.strip()[:200])
        self.repo.set_status(key, "draft", error=None)
        return self.view(key)

    def publish(self, key: str, revision: int, draft_sha: str) -> dict:
        session = self.repo.session(key)
        if session is None:
            raise RuleAuthoringError(404, "not_found", "没有找到这次规则任务")
        revisions = session["revisions"]
        if not revisions:
            raise RuleAuthoringError(409, "no_revision", "没有可发布的草稿")
        latest = revisions[-1]
        if revision != latest["revision"]:
            raise RuleAuthoringError(409, "stale_revision", "只能发布最新修订")
        if not latest["ok"] or not isinstance(latest.get("draft"), dict):
            raise RuleAuthoringError(409, "invalid_draft", "这条修订没有通过结构校验，不能发布")
        digest = draft_digest(latest["draft"])
        if digest != draft_sha:
            raise RuleAuthoringError(409, "digest_mismatch", "草稿内容已变化，请重新核对")
        existing = next(
            (row for row in session["publications"]
             if row["revision"] == revision and row["draft_sha"] == digest),
            None,
        )
        if existing is not None:
            return self.view(key)
        if latest["draft"].get("source") != session["source"]:
            raise RuleAuthoringError(409, "source_changed", "需求原文已更新，请重新生成草稿后再发布")
        expected_version = self._next_version(session["rule_set_id"])
        rule_set = dict(latest["draft"])
        rule_set["version"] = expected_version
        if rule_set.get("domain", session["domain"]) != session["domain"]:
            raise RuleAuthoringError(409, "domain_mismatch", "草稿领域与任务领域不一致，请重新生成")
        try:
            check_rule_set(rule_set)
            record = self.rule_sets.import_rule_set(
                rule_set,
                origin={
                    "origin_type": "authoring",
                    "session_id": key,
                    "revision": revision,
                    "draft_sha": digest,
                    "model": self.model,
                },
            )
        except ContractError as exc:
            raise RuleAuthoringError(422, "invalid_rule_set", "规则集未通过结构校验", exc.as_dict()) from exc
        except PrecheckRuleSetError as exc:
            raise RuleAuthoringError(exc.status, exc.code, exc.message, exc.detail) from exc
        self.repo.add_publication(
            str(uuid4()), key, revision, digest, rule_set["id"], rule_set["version"],
            record["snapshot_sha256"],
        )
        self.repo.set_status(key, "published", error=None)
        view = self.view(key)
        view["publication"] = view["latest_publication"]
        return view
