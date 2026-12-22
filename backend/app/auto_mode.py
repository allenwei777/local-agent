"""Zero-latency intent routing for the automatic work mode.

The local model itself is too slow to use as a classifier on every turn
(a single short classification call costs several seconds), so routing uses
explicit, deterministic intent cues. Explicit API modes are still respected;
only ``mode="auto"`` goes through these rules.
"""

import re

Mode = str

_GREETING_RE = re.compile(
    r"^[\s]*(?:你好|您好|嗨|哈喽|hi|hello|hey|在吗|谢谢|感谢|早上好|上午好|下午好|晚上好|晚安)[\s!！。,.，~～]*$",
    re.IGNORECASE,
)

_PURE_ARITH_RE = re.compile(r"\d[\d\s.]*[+*/×÷^][\d\s.(]*[\d)]")
_CALC_KEYWORD_RE = re.compile(
    r"(?:帮我|请|你)?\s*(?:算一下|算一算|算算|计算一下|计算|口算|等于多少|结果是多少)"
    r"[^0-9]{0,14}\d"
)

_DIAG_RE = re.compile(
    r"(?:(?:查|查看|看|检查)(?:一下|下)?\s*(?:本机|本地|当前|这台|这个|我的)?\s*(?:电脑|机器|系统)?\s*(?:的)?\s*"
    r"(?:端口\s*\d+|端口|进程|内存|cpu|磁盘|硬盘|系统信息|系统状态|系统配置|状态|配置))"
    r"|(?:本机|这台电脑|这个电脑|当前电脑|本地电脑|系统)\s*(?:的)?\s*(?:内存|cpu|磁盘|硬盘|端口|进程|系统信息|系统状态|状态|信息|配置)"
    r"|(?:系统信息|系统状态|本机信息|本机状态|内存占用|cpu占用|磁盘空间|磁盘使用|端口占用|check_port|system_info)",
    re.IGNORECASE,
)

_TOOL_RE = re.compile(r"(?:调用工具|使用工具|工具调用|用工具|agent模式|agent\s*工具)", re.IGNORECASE)

_KNOWLEDGE_RE = re.compile(
    r"(?:知识库|上传的|我上传|原文|出处|引用(?:来源|文献|内容)?|章节|条款|第[一二三四五六七八九十\d]+[章节条])"
    r"|(?:这份|这个|该|上述|上面的?)\s*(?:资料|文档|文件|报告|合同|规范|pdf|prd)?"
    r"|(?:文档|资料|文件|报告|合同|规范|pdf|prd)\s*(?:里|中|里面|内)"
    r"|根据\s*(?:以上|上述|这个)?\s*(?:文档|资料|文件|报告|合同|规范|prd)"
    r"|(?:总结|提炼|归纳|对比|查找|查询|引用)\s*(?:一下|下)?\s*(?:这份|这个|该)?\s*(?:文档|资料|文件|报告|合同|规范|pdf|prd)",
    re.IGNORECASE,
)


def is_smalltalk(text: str) -> bool:
    return bool(_GREETING_RE.match(text.strip()))


def needs_calculator(text: str) -> bool:
    value = text.strip()
    return bool(_PURE_ARITH_RE.search(value) or _CALC_KEYWORD_RE.search(value))


def needs_agent(text: str) -> bool:
    value = text.strip()
    return bool(_TOOL_RE.search(value) or _DIAG_RE.search(value) or needs_calculator(value))


def needs_knowledge(text: str) -> bool:
    return bool(_KNOWLEDGE_RE.search(text.strip()))


def route_mode(
    text: str,
    *,
    requested: str = "auto",
    has_scope_documents: bool = False,
    has_ready_documents: bool = False,
    has_images: bool = False,
    use_knowledge_base: bool = False,
) -> str:
    """Return chat / knowledge / agent for one user turn."""
    if requested in {"chat", "knowledge", "agent"}:
        return requested
    if use_knowledge_base:
        return "knowledge"
    if needs_agent(text):
        return "agent"
    if is_smalltalk(text):
        return "chat"
    # Image questions are answered by the vision model unless the message
    # also explicitly asks about documents.
    if has_images and not needs_knowledge(text):
        return "chat"
    # A conversation with explicitly attached documents is a document Q&A
    # conversation unless the message clearly asks for a tool action.
    if has_scope_documents:
        return "knowledge"
    if has_ready_documents and needs_knowledge(text):
        return "knowledge"
    return "chat"
