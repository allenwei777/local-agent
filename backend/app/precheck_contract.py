"""Aim 3 Step 1: structural contract for real precheck rules and material cases.

Pure standard library. This checks structure, references and evidence locations;
it does not extract facts from a model, evaluate rules, approve, or execute.
"""

import hashlib
import json
from typing import Any

from app.precheck_domains import ACTIVITY_REGISTRATION, DEFAULT_DOMAIN, get_domain

MAX_RULE_SOURCE_CHARS = 8000
MAX_MATERIAL_FILE_CHARS = 48000
MAX_ITEMS = 50
MAX_FILES = 5
MAX_JSON_BYTES = 512 * 1024

# Activity-registration aliases kept for older callers; new code resolves the
# allowed values through the rule set's domain pack.
FIELDS = set(ACTIVITY_REGISTRATION.fields)
EVENTS = set(ACTIVITY_REGISTRATION.events)
SCOPES = set(ACTIVITY_REGISTRATION.scopes)
RULE_KINDS = set(ACTIVITY_REGISTRATION.kinds)
FORMATS_BY_FIELD = {
    field: set(formats) for field, formats in ACTIVITY_REGISTRATION.formats_by_field.items()
}
EXPECTED_STATUSES = {
    "齐全", "缺项", "格式错误", "长度超限", "超出范围", "计算错误", "选填",
    "依据不全", "无依据", "规则冲突", "待确认",
}


class ContractError(ValueError):
    def __init__(self, code: str, path: str, message: str):
        self.code, self.path, self.message = code, path, message
        super().__init__(f"{path}: {message}")

    def as_dict(self) -> dict:
        return {"code": self.code, "path": self.path, "message": self.message}


def _require(ok: bool, code: str, path: str, message: str) -> None:
    if not ok:
        raise ContractError(code, path, message)


def _text(value: Any, path: str, limit: int, *, blank: bool = False) -> str:
    _require(type(value) is str, "invalid_type", path, "必须为字符串")
    _require(len(value) <= limit and (blank or bool(value.strip())),
             "invalid_text", path, "文本为空或超过长度上限")
    _require(not any(0xD800 <= ord(c) <= 0xDFFF for c in value),
             "invalid_text", path, "包含无效 Unicode 字符")
    return value


def _object(value: Any, keys: set[str], path: str) -> dict:
    _require(type(value) is dict, "invalid_type", path, "必须为对象")
    _require(set(value) == keys, "invalid_keys", path, "字段缺失或包含未定义字段")
    return value


def _list(value: Any, path: str, limit: int, *, nonempty: bool = False) -> list:
    _require(type(value) is list, "invalid_type", path, "必须为数组")
    _require(len(value) <= limit and (not nonempty or bool(value)),
             "invalid_count", path, "数组为空或超过数量上限")
    return value


def _ids(value: Any, path: str, limit: int, *, nonempty: bool = False) -> list[str]:
    rows = _list(value, path, limit, nonempty=nonempty)
    for i, row in enumerate(rows):
        _text(row, f"{path}[{i}]", 64)
    _require(len(set(rows)) == len(rows), "duplicate_id", path, "编号重复")
    return rows


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate_key", "$", "JSON 对象包含重复字段")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ContractError("invalid_json", "$", "JSON 不允许 NaN 或 Infinity")


def load_json(raw: str | bytes) -> Any:
    try:
        data = raw.encode("utf-8") if isinstance(raw, str) else raw
        _require(type(data) is bytes, "invalid_type", "$", "JSON 输入必须为文本或字节")
        _require(len(data) <= MAX_JSON_BYTES, "input_too_large", "$", "JSON 超过 512 KiB")
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_pairs,
                          parse_constant=_invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ContractError("invalid_json", "$", "JSON 编码、语法或嵌套无效") from exc


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _paragraphs(source: str) -> list[dict]:
    _text(source, "source", MAX_RULE_SOURCE_CHARS)
    return [{"id": f"P{i}", "line": i, "text": text}
            for i, text in enumerate(source.splitlines(), 1) if text.strip()]


def _number(value: Any, path: str) -> int | float:
    _require(type(value) in (int, float) and not isinstance(value, bool)
             and value == value and value not in (float("inf"), float("-inf")),
             "invalid_type", path, "必须为有限数字")
    return value


def _constraint(rule: dict, path: str, pack) -> None:
    kind, field, value = rule["kind"], rule["field"], rule["constraint"]
    if kind in {"required", "optional"}:
        _require(value is None, "invalid_constraint", path + ".constraint",
                 "必填/选填规则不能带约束")
        return
    _require(type(value) is dict, "invalid_constraint", path + ".constraint",
             "约束必须为对象")
    if kind == "format":
        _object(value, {"format"}, path + ".constraint")
        fmt = _text(value["format"], path + ".constraint.format", 32)
        allowed = set(pack.formats_by_field.get(field, ()))
        _require(fmt in allowed, "invalid_constraint", path + ".constraint.format",
                 f"{field} 不支持该格式约束")
    elif kind == "length":
        _object(value, {"min", "max"}, path + ".constraint")
        low = _number(value["min"], path + ".constraint.min")
        high = _number(value["max"], path + ".constraint.max")
        _require(low >= 0 and high > low, "invalid_constraint", path + ".constraint",
                 "长度约束要求 0 <= min < max")
    elif kind == "range":
        _object(value, {"min", "max"}, path + ".constraint")
        low = _number(value["min"], path + ".constraint.min")
        high = _number(value["max"], path + ".constraint.max")
        _require(high > low, "invalid_constraint", path + ".constraint",
                 "范围约束要求 min < max")
    elif kind == "formula":
        _object(value, {"left", "operator", "right", "tolerance"}, path + ".constraint")
        left = _text(value["left"], path + ".constraint.left", 64)
        operator = _text(value["operator"], path + ".constraint.operator", 32)
        rights = _ids(value["right"], path + ".constraint.right", len(pack.fields), nonempty=True)
        tolerance = _number(value["tolerance"], path + ".constraint.tolerance")
        _require(operator == "sum", "unsupported_value", path + ".constraint.operator",
                 "公式只支持 sum")
        _require(left in pack.fields and all(item in pack.fields for item in rights),
                 "unsupported_value", path + ".constraint", "公式引用了当前领域不支持的字段")
        _require(left == field, "invalid_constraint", path + ".constraint",
                 "公式规则的 field 必须等于 left")
        _require(left not in rights, "invalid_constraint", path + ".constraint",
                 "公式左右字段不能重复")
        _require(left in pack.numeric_fields and all(item in pack.numeric_fields for item in rights),
                 "invalid_constraint", path + ".constraint", "公式字段必须是数值字段")
        _require(0 <= tolerance <= 1_000_000, "invalid_constraint", path + ".constraint.tolerance",
                 "容差必须为非负数")
    else:
        raise ContractError("unsupported_value", path + ".kind", "不支持此规则类型")


def check_rule_set(rule_set: Any) -> dict:
    """Validate a rule set, its source references and paragraph coverage."""
    if type(rule_set) is not dict:
        raise ContractError("invalid_type", "rule_set", "必须为对象")
    required_keys = {"id", "version", "title", "source", "rules", "issues", "coverage"}
    _require(set(rule_set) in (required_keys, required_keys | {"domain"}),
             "invalid_keys", "rule_set", "字段缺失或包含未定义字段")
    domain_key = rule_set.get("domain", DEFAULT_DOMAIN)
    try:
        pack = get_domain(domain_key)
    except ValueError as exc:
        raise ContractError("unsupported_value", "rule_set.domain", "不支持的材料领域") from exc
    _text(rule_set["id"], "rule_set.id", 64)
    _text(rule_set["version"], "rule_set.version", 32)
    _text(rule_set["title"], "rule_set.title", 200)
    rows = _paragraphs(rule_set["source"])
    pids = {row["id"] for row in rows}
    rules = _list(rule_set["rules"], "rule_set.rules", MAX_ITEMS)
    issues = _list(rule_set["issues"], "rule_set.issues", MAX_ITEMS)
    coverage = _list(rule_set["coverage"], "rule_set.coverage", len(rows))

    objects, evidence, rule_ids, issue_ids = {}, {}, set(), set()
    for kind, entries in (("rules", rules), ("issues", issues)):
        keys = ({"id", "field", "event", "scope", "kind", "constraint", "exception_of", "evidence"}
                if kind == "rules" else {"id", "kind", "question", "evidence", "related_rules"})
        for i, item in enumerate(entries):
            path = f"rule_set.{kind}[{i}]"
            _object(item, keys, path)
            key = _text(item["id"], path + ".id", 64)
            _require(key not in objects, "duplicate_id", path + ".id", "规则和问题编号必须全局唯一")
            refs = _ids(item["evidence"], path + ".evidence", len(rows), nonempty=True)
            _require(set(refs) <= pids, "unknown_paragraph", path + ".evidence",
                     "引用了不存在的原文段落")
            objects[key], evidence[key] = item, set(refs)
            (rule_ids if kind == "rules" else issue_ids).add(key)
            if kind == "rules":
                _require(_text(item["field"], path + ".field", 64) in pack.fields,
                         "unsupported_value", path + ".field", "不支持此字段")
                _require(_text(item["event"], path + ".event", 64) in pack.events,
                         "unsupported_value", path + ".event", "不支持此活动范围")
                _require(_text(item["scope"], path + ".scope", 64) in pack.scopes,
                         "unsupported_value", path + ".scope", "不支持此人群范围")
                _require(_text(item["kind"], path + ".kind", 64) in pack.kinds,
                         "unsupported_value", path + ".kind", "不支持此规则类型")
                _constraint(item, path, pack)
                if item["exception_of"] is not None:
                    _text(item["exception_of"], path + ".exception_of", 64)
            else:
                _require(_text(item["kind"], path + ".kind", 64) in {"ambiguity", "conflict", "unsupported"},
                         "unsupported_value", path + ".kind", "不支持此问题分类")
                _text(item["question"], path + ".question", 2000)
                _ids(item["related_rules"], path + ".related_rules", MAX_ITEMS)

    for i, rule in enumerate(rules):
        parent = rule["exception_of"]
        if parent is None:
            continue
        path = f"rule_set.rules[{i}].exception_of"
        _require(parent in rule_ids and parent != rule["id"], "invalid_exception", path,
                 "例外必须引用另一条现有规则")
        base = objects[parent]
        _require(base["exception_of"] is None and base["scope"] == "all"
                 and rule["scope"] != "all" and base["field"] == rule["field"]
                 and base["event"] == rule["event"]
                 and base["kind"] in {"required", "optional"}
                 and rule["kind"] in {"required", "optional"} and base["kind"] != rule["kind"],
                 "invalid_exception", path, "仅支持同字段、同活动、通用范围的一层必填/选填例外")
    for i, issue in enumerate(issues):
        _require(set(issue["related_rules"]) <= rule_ids, "unknown_rule",
                 f"rule_set.issues[{i}].related_rules", "关联规则不存在")

    seen, connected = set(), set()
    for i, entry in enumerate(coverage):
        path = f"rule_set.coverage[{i}]"
        _object(entry, {"paragraph_id", "kind", "target_ids", "reason"}, path)
        pid = _text(entry["paragraph_id"], path + ".paragraph_id", 64)
        _require(pid in pids, "unknown_paragraph", path, "对账段落不存在")
        _require(pid not in seen, "duplicate_id", path, "对账段落重复")
        seen.add(pid)
        kind = _text(entry["kind"], path + ".kind", 64)
        targets = _ids(entry["target_ids"], path + ".target_ids", MAX_ITEMS * 2)
        _text(entry["reason"], path + ".reason", 2000, blank=True)
        if kind in {"rule", "issue", "mixed"}:
            allowed = rule_ids if kind == "rule" else issue_ids if kind == "issue" else rule_ids | issue_ids
            _require(bool(targets) and set(targets) <= allowed, "invalid_target",
                     path + ".target_ids", "对账目标为空、不存在或类型不匹配")
            if kind == "mixed":
                _require(bool(set(targets) & rule_ids) and bool(set(targets) & issue_ids),
                         "invalid_target", path, "mixed 必须同时关联规则和问题")
            for target in targets:
                _require(pid in evidence[target], "evidence_mismatch", path,
                         "对账与目标引用不一致")
                connected.add((target, pid))
        else:
            _require(kind in {"background", "excluded"}, "unsupported_value", path + ".kind",
                     "不支持此对账分类")
            _require(not targets and bool(entry["reason"].strip()), "invalid_target", path,
                     "背景或排除项须说明理由且不能关联规则")
    _require(seen == pids, "coverage_gap", "rule_set.coverage", "原文有未对账段落")
    for key, refs in evidence.items():
        _require(all((key, pid) in connected for pid in refs), "coverage_gap",
                 "rule_set.coverage", "规则或问题引用未完整进入原文对账")

    return {"snapshot_sha256": _digest(rule_set), "paragraphs": len(rows),
            "rules": len(rules), "issues": len(issues), "contract_valid": True,
            "domain": pack.key, "semantic_review": "not_performed",
            "confirmed": False, "executed": False}


def _file_lines(files: Any) -> dict[str, dict]:
    rows = _list(files, "material.files", MAX_FILES, nonempty=True)
    result = {}
    for i, item in enumerate(rows):
        path = f"material.files[{i}]"
        _object(item, {"file_id", "name", "text"}, path)
        file_id = _text(item["file_id"], path + ".file_id", 64)
        _require(file_id not in result, "duplicate_id", path + ".file_id", "文件编号重复")
        _text(item["name"], path + ".name", 200)
        text = _text(item["text"], path + ".text", MAX_MATERIAL_FILE_CHARS, blank=True)
        result[file_id] = {"lines": text.splitlines(), "text": text}
    return result


def check_material_case(material: Any, rule_set: dict) -> dict:
    """Validate a material case and its fact evidence positions against a rule set."""
    _object(material, {"id", "rule_set_id", "rule_set_version", "event", "applicant",
                       "files", "facts", "expected"}, "material")
    pack = get_domain(rule_set.get("domain", DEFAULT_DOMAIN))
    _text(material["id"], "material.id", 64)
    _require(material["rule_set_id"] == rule_set["id"], "unknown_rule_set",
             "material.rule_set_id", "规则集编号不匹配")
    _require(material["rule_set_version"] == rule_set["version"], "unknown_rule_set",
             "material.rule_set_version", "规则集版本不匹配")
    _require(_text(material["event"], "material.event", 64) in pack.material_events,
             "unsupported_value", "material.event", "不支持此活动范围")
    _require(_text(material["applicant"], "material.applicant", 64) in pack.material_scopes,
             "unsupported_value", "material.applicant", "不支持此人群范围")
    files = _file_lines(material["files"])
    facts = _list(material["facts"], "material.facts", MAX_ITEMS)
    seen_fields = set()
    for i, fact in enumerate(facts):
        path = f"material.facts[{i}]"
        _object(fact, {"field", "present", "value", "evidence"}, path)
        field = _text(fact["field"], path + ".field", 64)
        _require(field in pack.fields, "unsupported_value", path + ".field", "不支持此字段")
        _require(field not in seen_fields, "duplicate_id", path + ".field", "字段事实重复")
        seen_fields.add(field)
        present = fact["present"]
        _require(present is None or type(present) is bool, "invalid_type", path + ".present",
                 "present 必须为布尔值或 null")
        if fact["value"] is not None:
            _text(fact["value"], path + ".value", 2000, blank=True)
        evidence = _list(fact["evidence"], path + ".evidence", MAX_FILES)
        if present is True:
            _require(bool(evidence), "missing_evidence", path + ".evidence",
                     "已出现的事实必须给出材料原文证据")
        else:
            _require(not evidence, "unexpected_evidence", path + ".evidence",
                     "未出现或无法判断的事实不应带原文证据")
        for j, cite in enumerate(evidence):
            cpath = f"{path}.evidence[{j}]"
            _object(cite, {"file_id", "start_line", "end_line", "quote"}, cpath)
            file_id = _text(cite["file_id"], cpath + ".file_id", 64)
            _require(file_id in files, "unknown_file", cpath + ".file_id", "引用了不存在的材料文件")
            start, end = cite["start_line"], cite["end_line"]
            _require(type(start) is int and type(end) is int and 1 <= start <= end
                     <= len(files[file_id]["lines"]), "invalid_location", cpath,
                     "行号超出文件范围")
            quote = _text(cite["quote"], cpath + ".quote", 2000)
            _require(quote in "\n".join(files[file_id]["lines"][start - 1:end]),
                     "quote_mismatch", cpath + ".quote", "引用文本不在指定行范围内")

    expected = _object(material["expected"], {"fields"}, "material.expected")
    fields = _list(expected["fields"], "material.expected.fields", MAX_ITEMS, nonempty=True)
    seen_expected = set()
    rule_ids = {r["id"] for r in rule_set["rules"]}
    for i, row in enumerate(fields):
        path = f"material.expected.fields[{i}]"
        _object(row, {"field", "statuses", "rule_ids"}, path)
        field = _text(row["field"], path + ".field", 64)
        _require(field in pack.fields and field not in seen_expected, "invalid_expected", path + ".field",
                 "检查字段未知或重复")
        seen_expected.add(field)
        statuses = _ids(row["statuses"], path + ".statuses", 8, nonempty=True)
        _require(set(statuses) <= EXPECTED_STATUSES, "unsupported_value", path + ".statuses",
                 "包含未定义的预期状态")
        ids = _ids(row["rule_ids"], path + ".rule_ids", MAX_ITEMS)
        _require(set(ids) <= rule_ids, "unknown_rule", path + ".rule_ids", "预期引用的规则不存在")
        no_rule_status = {"依据不全", "无依据"} & set(statuses)
        _require((not ids) if no_rule_status else bool(ids), "invalid_expected",
                 path + ".rule_ids", "预期规则引用与状态不一致")
    return {"snapshot_sha256": _digest({"rule_set": rule_set, "material": material}),
            "files": len(files), "facts": len(facts), "expected_fields": len(fields),
            "contract_valid": True, "semantic_review": "not_performed",
            "confirmed": False, "executed": False}
