"""Multi-format document extraction regressions."""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingest.file_text import extract_text
from app.main import create_app
from tests.test_chat_api import FakeModel
from tests.test_knowledge import Embedding


def zip_bytes(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_json_and_csv_and_html_extract():
    data = json.dumps({"service": "蓝莓服务", "timeout": 73}, ensure_ascii=False).encode()
    text = extract_text("config.json", data)
    assert "蓝莓服务" in text and '"timeout": 73' in text
    with pytest.raises(ValueError, match="JSON 格式无效"):
        extract_text("bad.json", b"{bad")

    csv_text = extract_text("params.csv", "名称,超时\n蓝莓,73\n".encode())
    assert "| 名称 | 超时 |" in csv_text and "| 蓝莓 | 73 |" in csv_text

    html = extract_text("page.html", "<html><script>x()</script><p>Hello &amp; 蓝莓</p></html>".encode())
    assert "Hello & 蓝莓" in html and "x()" not in html


def test_xlsx_extract_with_shared_strings():
    data = zip_bytes({
        "xl/workbook.xml": '''<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="参数" sheetId="1" r:id="rId1"/></sheets></workbook>''',
        "xl/_rels/workbook.xml.rels": '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>''',
        "xl/sharedStrings.xml": '''<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>名称</t></si><si><t>超时</t></si><si><t>蓝莓</t></si></sst>''',
        "xl/worksheets/sheet1.xml": '''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row><row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>73</v></c></row></sheetData></worksheet>''',
    })
    text = extract_text("params.xlsx", data)
    assert "## 参数" in text
    assert "| 名称 | 超时 |" in text
    assert "| 蓝莓 | 73 |" in text


def test_docx_and_pptx_extract():
    docx = zip_bytes({
        "word/document.xml": '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>项目</w:t></w:r></w:p><w:p><w:r><w:t>蓝莓超时73秒。</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc></w:tr><w:tr><w:tc><w:p><w:r><w:t>1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>2</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>''',
    })
    text = extract_text("doc.docx", docx)
    assert "# 项目" in text and "蓝莓超时73秒。" in text
    assert "| A | B |" in text and "| 1 | 2 |" in text

    pptx = zip_bytes({
        "ppt/slides/slide1.xml": '''<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>方案标题</a:t></a:r></a:p><a:p><a:r><a:t>关键结论</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>''',
    })
    text = extract_text("deck.pptx", pptx)
    assert "## 幻灯片 1" in text and "方案标题" in text and "关键结论" in text


def test_pdf_extract():
    content = b"BT /F1 12 Tf 20 100 Td (Hello PDF 73) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    text = extract_text("sample.pdf", bytes(out))
    assert "## 第 1 页" in text and "Hello PDF 73" in text


def test_unsupported_type_rejected():
    with pytest.raises(ValueError, match="暂不支持该文件类型"):
        extract_text("payload.exe", b"hello")


def test_api_accepts_json_and_xlsx_upload(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, db_path=tmp_path / "db.sqlite",
                        lancedb_dir=tmp_path / "lance", llm_model="test:local")
    app = create_app(settings, FakeModel())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        app.state.knowledge.embedding = Embedding()
        response = client.post("/api/documents", files={
            "file": ("config.json", json.dumps({"service": "蓝莓服务", "timeout": 73}, ensure_ascii=False).encode(), "application/json")
        })
        assert response.status_code == 200, response.text
        doc = response.json()
        client.portal.call(app.state.knowledge.queue.join)
        page = client.get(f"/api/documents/{doc['document_id']}").json()
        content = "".join(chunk["text"] for chunk in page["chunks"])
        assert "蓝莓服务" in content and '"timeout": 73' in content
