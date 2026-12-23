"""Aim 3 Step 2: validate, freeze and read versioned precheck rule sets."""

from __future__ import annotations

from typing import Any

from app.precheck_contract import ContractError, check_rule_set
from app.store.precheck_rules import PrecheckRuleSetRepository


class PrecheckRuleSetError(Exception):
    def __init__(self, status: int, code: str, message: str, detail: Any = None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


class PrecheckRuleSetService:
    def __init__(self, repo: PrecheckRuleSetRepository):
        self.repo = repo

    def _view(self, record: dict | None, rule_set_id: str, version: str) -> dict:
        if record is None:
            raise PrecheckRuleSetError(404, "not_found", "没有找到该规则集版本")
        return record

    def import_rule_set(self, rule_set: Any, *, origin: dict | None = None) -> dict:
        try:
            result = check_rule_set(rule_set)
        except ContractError as exc:
            raise PrecheckRuleSetError(
                422, "invalid_rule_set", "规则集未通过结构校验", exc.as_dict()
            ) from exc
        rule_set_id, version = rule_set["id"], rule_set["version"]
        if self.repo.exists(rule_set_id, version):
            raise PrecheckRuleSetError(
                409, "version_exists", "规则集版本已存在，已冻结版本不能覆盖"
            )
        record = self.repo.create(rule_set, result["snapshot_sha256"], origin=origin)
        return record

    def list_versions(self, rule_set_id: str | None = None) -> dict:
        versions = self.repo.list_versions(rule_set_id)
        return {
            "rule_sets": versions,
            "active": {
                item["rule_set_id"]: item["version"]
                for item in versions if item["active"]
            },
        }

    def get_version(self, rule_set_id: str, version: str) -> dict:
        record = self._view(self.repo.get(rule_set_id, version), rule_set_id, version)
        try:
            result = check_rule_set(record["rule_set"])
        except ContractError as exc:
            raise PrecheckRuleSetError(
                500, "corrupt_rule_set", "冻结规则集完整性校验失败", exc.as_dict()
            ) from exc
        if result["snapshot_sha256"] != record["snapshot_sha256"]:
            raise PrecheckRuleSetError(
                500, "digest_mismatch", "冻结规则集摘要不一致，拒绝返回可能被改写的版本"
            )
        record["contract_valid"] = True
        return record

    def activate(self, rule_set_id: str, version: str) -> dict:
        record = self._view(self.repo.get(rule_set_id, version), rule_set_id, version)
        self.repo.activate(rule_set_id, version)
        record["active"] = True
        return record

    def reject_modification(self, rule_set_id: str, version: str) -> None:
        record = self._view(self.repo.get(rule_set_id, version), rule_set_id, version)
        raise PrecheckRuleSetError(
            409, "frozen_version",
            f"规则集版本 {record['rule_set_id']}@{record['version']} 已冻结，不能修改；请导入新版本",
        )
