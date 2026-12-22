"""Extract readable Markdown-ish text from common uploaded document formats."""

from __future__ import annotations

import csv
import io
import json
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".log", ".toml", ".ini", ".cfg", ".conf", ".properties", ".env",
}
CODE_LANGUAGES = {
    ".py": "python", ".js": "javascript", ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx",
    ".java": "java", ".go": "go", ".rs": "rust", ".c": "c", ".cpp": "cpp", ".h": "c",
    ".hpp": "cpp", ".cs": "csharp", ".rb": "ruby", ".php": "php", ".swift": "swift",
    ".kt": "kotlin", ".kts": "kotlin", ".sql": "sql", ".sh": "bash", ".bash": "bash",
    ".zsh": "bash", ".css": "css", ".scss": "scss", ".less": "less", ".vue": "vue",
    ".svelte": "svelte",
}
STRUCTURED_EXTENSIONS = {
    ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".xml", ".html", ".htm",
}
OFFICE_EXTENSIONS = {".xlsx", ".docx", ".pptx", ".pdf"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | set(CODE_LANGUAGES) | STRUCTURED_EXTENSIONS | OFFICE_EXTENSIONS
SUPPORTED_LABEL = (
    "Markdown / TXT / JSON / JSONL / CSV / TSV / YAML / XML / HTML / 代码文件 / "
    "XLSX / DOCX / PPTX / PDF"
)
MAX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("无法识别文件编码，请保存为 UTF-8 或 GBK 后重试")
    if not text.strip():
        raise ValueError("文件内容为空")
    if "\x00" in text:
        raise ValueError("文件包含二进制内容，无法作为文本读取")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _cell(value: object) -> str:
    return str(value).replace("\r", "").replace("\n", "<br>").replace("|", "\\|").strip()


def _markdown_table(rows: list[list[object]]) -> str:
    cleaned = [[_cell(value) for value in row] for row in rows]
    cleaned = [row for row in cleaned if any(cell for cell in row)]
    if not cleaned:
        return ""
    width = max(len(row) for row in cleaned)
    cleaned = [row + [""] * (width - len(row)) for row in cleaned]
    header = cleaned[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in cleaned[1:])
    return "\n".join(lines)


def _parse_json(text: str, *, jsonl: bool = False) -> str:
    if jsonl:
        items = []
        for lineno, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSONL 第 {lineno} 行格式无效") from exc
        if not items:
            raise ValueError("JSONL 文件没有有效记录")
        return "```json\n" + json.dumps(items, ensure_ascii=False, indent=2) + "\n```"
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式无效（第 {exc.lineno} 行）") from exc
    return "```json\n" + json.dumps(value, ensure_ascii=False, indent=2) + "\n```"


def _parse_delimited(text: str, delimiter: str) -> str:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("表格文件为空")
    table = _markdown_table(rows)
    return table if table else ""


def _parse_yaml(text: str) -> str:
    try:
        import yaml
    except ImportError:
        return text
    try:
        value = yaml.safe_load(text)
    except Exception as exc:
        raise ValueError("YAML 格式无效") from exc
    if value is None:
        raise ValueError("YAML 文件为空")
    return "```yaml\n" + yaml.safe_dump(value, allow_unicode=True, sort_keys=False) + "```"


class _HTMLTextParser(HTMLParser):
    BLOCK_TAGS = {"p", "div", "section", "article", "header", "footer", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.BLOCK_TAGS or tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _parse_html(text: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style|noscript)\b[^>]*>.*?</\1>", " ", text)
    parser = _HTMLTextParser()
    parser.feed(cleaned)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in "".join(parser.parts).splitlines()]
    output = "\n".join(line for line in lines if line)
    if not output:
        raise ValueError("HTML 中没有可提取的文字")
    return output


def _parse_xml(text: str) -> str:
    output = unescape(re.sub(r"(?s)<[^>]+>", " ", text))
    output = re.sub(r"[ \t]+", " ", output)
    output = re.sub(r"\n\s*\n+", "\n\n", output).strip()
    if not output:
        raise ValueError("XML 中没有可提取的文字")
    return output


def _open_zip(data: bytes, kind: str) -> ZipFile:
    try:
        archive = ZipFile(io.BytesIO(data))
    except BadZipFile as exc:
        raise ValueError(f"文件损坏或不是有效的 {kind} 文件") from exc
    total = sum(item.file_size for item in archive.infolist())
    if total > MAX_UNCOMPRESSED_BYTES:
        raise ValueError(f"{kind} 解压后内容过大，无法索引")
    return archive


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element, name: str):
    return [child for child in element if _local(child.tag) == name]


def _descendants(element, name: str):
    return [node for node in element.iter() if _local(node.tag) == name]


def _column_index(ref: str) -> int | None:
    match = re.match(r"^([A-Za-z]+)\d*$", ref)
    if not match:
        return None
    value = 0
    for char in match[1].upper():
        value = value * 26 + ord(char) - 64
    return value - 1


def _xlsx_text(data: bytes) -> str:
    archive = _open_zip(data, "XLSX")
    with archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in _descendants(root, "si"):
                shared.append("".join(node.text or "" for node in _descendants(item, "t")))
        relationships: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rel_root = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
            for rel in _descendants(rel_root, "Relationship"):
                relationships[rel.attrib.get("Id", "")] = rel.attrib.get("Target", "")
        sheets: list[tuple[str, str]] = []
        if "xl/workbook.xml" in names:
            book = ET.fromstring(archive.read("xl/workbook.xml"))
            for sheet in _descendants(book, "sheet"):
                name = sheet.attrib.get("name", "Sheet")
                rid = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id") or sheet.attrib.get("id", "")
                target = relationships.get(rid, "")
                if target.startswith("/"):
                    target = target.lstrip("/")
                elif target and not target.startswith("xl/"):
                    target = "xl/" + target
                if target in names:
                    sheets.append((name, target))
        if not sheets:
            fallback = sorted(
                (name for name in names if re.match(r"xl/worksheets/sheet\d+\.xml$", name)),
                key=lambda name: int(re.search(r"(\d+)", name).group(1)),
            )
            sheets = [(f"Sheet {index + 1}", name) for index, name in enumerate(fallback)]
        blocks: list[str] = []
        for sheet_name, target in sheets:
            root = ET.fromstring(archive.read(target))
            rows: list[list[str]] = []
            for row in _descendants(root, "row"):
                cells: dict[int, str] = {}
                next_col = 0
                for cell in _children(row, "c"):
                    ref = cell.attrib.get("r", "")
                    col = _column_index(ref)
                    if col is None:
                        col = next_col
                    next_col = col + 1
                    kind = cell.attrib.get("t", "")
                    value = ""
                    if kind == "inlineStr":
                        value = "".join(node.text or "" for node in _descendants(cell, "t"))
                    else:
                        raw = _descendants(cell, "v")
                        raw_text = raw[0].text if raw and raw[0].text else ""
                        if kind == "s":
                            try:
                                value = shared[int(raw_text)]
                            except (ValueError, IndexError):
                                value = raw_text
                        elif kind == "b":
                            value = "TRUE" if raw_text == "1" else "FALSE"
                        else:
                            value = raw_text
                    cells[col] = value
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(index, "") for index in range(width)])
            table = _markdown_table(rows)
            if table:
                blocks.append(f"## {sheet_name}\n\n{table}")
        if not blocks:
            raise ValueError("XLSX 文件中没有可读取的单元格内容")
        return "\n\n".join(blocks)


def _paragraph_text(paragraph) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        name = _local(node.tag)
        if name == "t":
            parts.append(node.text or "")
        elif name == "tab":
            parts.append("\t")
        elif name in {"br", "cr"}:
            parts.append("\n")
    return "".join(parts).strip()


def _docx_text(data: bytes) -> str:
    archive = _open_zip(data, "DOCX")
    with archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("DOCX 文件缺少正文内容")
        root = ET.fromstring(archive.read("word/document.xml"))
        bodies = _descendants(root, "body")
        if not bodies:
            raise ValueError("DOCX 文件缺少正文内容")
        lines: list[str] = []
        for child in bodies[0]:
            name = _local(child.tag)
            if name == "p":
                text = _paragraph_text(child)
                if not text:
                    continue
                style_nodes = [node for node in child.iter() if _local(node.tag) == "pStyle"]
                style = style_nodes[0].attrib.get(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", ""
                ) if style_nodes else ""
                match = re.search(r"(?:Heading|Title|标题)\s*([1-6])", style)
                if match:
                    text = "#" * int(match[1]) + " " + text
                lines.append(text)
            elif name == "tbl":
                rows: list[list[str]] = []
                for row in _children(child, "tr"):
                    cells = []
                    for cell in _children(row, "tc"):
                        texts = [_paragraph_text(p) for p in _descendants(cell, "p")]
                        cells.append("\n".join(text for text in texts if text))
                    if any(cells):
                        rows.append(cells)
                table = _markdown_table(rows)
                if table:
                    lines.append(table)
        output = "\n\n".join(lines).strip()
        if not output:
            raise ValueError("DOCX 文件中没有可提取的文字")
        return output


def _pptx_text(data: bytes) -> str:
    archive = _open_zip(data, "PPTX")
    with archive:
        slide_names = sorted(
            (name for name in archive.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", name)),
            key=lambda name: int(re.search(r"(\d+)", name).group(1)),
        )
        blocks: list[str] = []
        for index, name in enumerate(slide_names, 1):
            root = ET.fromstring(archive.read(name))
            lines: list[str] = []
            for paragraph in _descendants(root, "p"):
                text = "".join(node.text or "" for node in _descendants(paragraph, "t")).strip()
                if text:
                    lines.append(text)
            if lines:
                blocks.append(f"## 幻灯片 {index}\n\n" + "\n\n".join(lines))
        if not blocks:
            raise ValueError("PPTX 文件中没有可提取的文字")
        return "\n\n".join(blocks)


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("当前环境缺少 PDF 解析组件 pypdf，请安装后重试") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if getattr(reader, "is_encrypted", False):
            try:
                if reader.decrypt("") == 0:
                    raise ValueError("加密 PDF 无法读取，请先解除密码保护")
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError("加密 PDF 无法读取，请先解除密码保护") from exc
        pages: list[str] = []
        for index, page in enumerate(reader.pages, 1):
            text = (page.extract_text() or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            if text:
                pages.append(f"## 第 {index} 页\n\n{text}")
        if not pages:
            raise ValueError("PDF 中没有可提取的文字（可能是扫描件，需要 OCR）")
        return "\n\n".join(pages)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 解析失败，请确认文件完整且未加密") from exc


def extract_text(filename: str, data: bytes) -> str:
    """Convert an uploaded file into indexable Markdown-friendly text."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"暂不支持该文件类型（支持 {SUPPORTED_LABEL}）")
    if not data:
        raise ValueError("文件内容为空")
    if suffix in TEXT_EXTENSIONS:
        return _decode_text(data)
    if suffix in CODE_LANGUAGES:
        return f"```{CODE_LANGUAGES[suffix]}\n{_decode_text(data)}\n```"
    if suffix in {".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".html", ".htm", ".xml"}:
        text = _decode_text(data)
        if suffix == ".json":
            return _parse_json(text)
        if suffix == ".jsonl":
            return _parse_json(text, jsonl=True)
        if suffix == ".csv":
            return _parse_delimited(text, ",")
        if suffix == ".tsv":
            return _parse_delimited(text, "\t")
        if suffix in {".yaml", ".yml"}:
            return _parse_yaml(text)
        if suffix in {".html", ".htm"}:
            return _parse_html(text)
        return _parse_xml(text)
    if suffix == ".xlsx":
        return _xlsx_text(data)
    if suffix == ".docx":
        return _docx_text(data)
    if suffix == ".pptx":
        return _pptx_text(data)
    if suffix == ".pdf":
        return _pdf_text(data)
    raise ValueError(f"暂不支持该文件类型（支持 {SUPPORTED_LABEL}）")
