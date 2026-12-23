"""Domain packs for material precheck.

A domain pack defines the fields, event/audience scopes, supported rule kinds and
format constraints for one material type. Rule sets without a ``domain`` field
remain compatible with the original activity-registration pack.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_DOMAIN = "activity_registration"


@dataclass(frozen=True)
class DomainPack:
    key: str
    label: str
    fields: tuple[str, ...]
    field_labels: dict[str, str]
    events: dict[str, str]
    material_events: tuple[str, ...]
    scopes: dict[str, str]
    material_scopes: tuple[str, ...]
    kinds: tuple[str, ...]
    kind_labels: dict[str, str]
    formats_by_field: dict[str, tuple[str, ...]]
    format_labels: dict[str, str]
    numeric_fields: tuple[str, ...]

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "fields": list(self.fields),
            "field_labels": self.field_labels,
            "events": self.events,
            "material_events": list(self.material_events),
            "scopes": self.scopes,
            "material_scopes": list(self.material_scopes),
            "kinds": list(self.kinds),
            "kind_labels": self.kind_labels,
            "formats_by_field": {
                field: list(formats) for field, formats in self.formats_by_field.items()
            },
            "format_labels": self.format_labels,
            "numeric_fields": list(self.numeric_fields),
        }


ACTIVITY_REGISTRATION = DomainPack(
    key="activity_registration",
    label="活动报名材料",
    fields=("申请人姓名", "联系人邮箱", "手机号", "年龄"),
    field_labels={
        "申请人姓名": "申请人姓名",
        "联系人邮箱": "联系人邮箱",
        "手机号": "手机号",
        "年龄": "年龄",
    },
    events={
        "all": "全部活动",
        "campus": "校园交流会",
        "community": "社区志愿活动",
        "lecture": "公开讲座",
    },
    material_events=("campus", "community", "lecture"),
    scopes={"all": "所有人", "student": "学生", "staff": "工作人员"},
    material_scopes=("student", "staff"),
    kinds=("required", "optional", "format", "length", "range"),
    kind_labels={
        "required": "必填",
        "optional": "选填",
        "format": "格式",
        "length": "长度",
        "range": "范围",
    },
    formats_by_field={
        "联系人邮箱": ("email",),
        "手机号": ("phone_cn",),
    },
    format_labels={
        "email": "邮箱格式",
        "phone_cn": "中国大陆手机号",
    },
    numeric_fields=("年龄",),
)

INVOICE = DomainPack(
    key="invoice",
    label="发票",
    fields=(
        "发票号码", "开票日期", "购买方名称", "销售方名称",
        "金额", "税额", "税率", "价税合计",
    ),
    field_labels={
        "发票号码": "发票号码",
        "开票日期": "开票日期",
        "购买方名称": "购买方名称",
        "销售方名称": "销售方名称",
        "金额": "金额",
        "税额": "税额",
        "税率": "税率",
        "价税合计": "价税合计",
    },
    events={"all": "全部"},
    material_events=("all",),
    scopes={"all": "全部"},
    material_scopes=("all",),
    kinds=("required", "optional", "format", "length", "range", "formula"),
    kind_labels={
        "required": "必填",
        "optional": "选填",
        "format": "格式",
        "length": "长度",
        "range": "范围",
        "formula": "公式",
    },
    formats_by_field={
        "发票号码": ("invoice_no",),
        "开票日期": ("date_iso",),
    },
    format_labels={
        "invoice_no": "8–20 位数字发票号码",
        "date_iso": "YYYY-MM-DD 日期",
    },
    numeric_fields=("金额", "税额", "税率", "价税合计"),
)

DOMAINS = {pack.key: pack for pack in (ACTIVITY_REGISTRATION, INVOICE)}


def get_domain(key: str | None) -> DomainPack:
    resolved = key or DEFAULT_DOMAIN
    pack = DOMAINS.get(resolved)
    if pack is None:
        raise ValueError(f"unsupported domain: {resolved}")
    return pack


def list_domains() -> list[dict]:
    return [pack.as_dict() for pack in DOMAINS.values()]
