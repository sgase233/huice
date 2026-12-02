"""惠说惠做 HTTP 层：三态文案、未绑定企业、会话与上传的错误面。

用替身仓储（`app.state.assistant`），不连数据库；企业画像读取用现有 FakeRepository。
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import auth as auth_tools

PASSWORD = "correct-horse-battery-9"
ORIGIN = "http://127.0.0.1:5173"


class StubAssistant:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.files: dict = {}
        self.reset_calls = 0

    def get_session(self, user_id):
        return {"messages": self.messages, "summary": "", "updated_at": None}

    def append_messages(self, user_id, *, new_messages, summary=None):
        self.messages.extend(new_messages)
        return self.messages

    def reset_session(self, user_id):
        self.messages = []
        self.files = {}
        self.reset_calls += 1

    def save_file(self, user_id, *, name, kind, text, page_count, pages=None):
        file_id = uuid4()
        self.files[str(file_id)] = {
            "id": file_id,
            "file_name": name,
            "kind": kind,
            "text": text,
            "page_count": page_count,
            "char_count": len(text),
            "pages": pages or [],
        }
        return file_id

    def get_files(self, user_id, file_ids):
        return [self.files[str(item)] for item in file_ids if str(item) in self.files]


@pytest.fixture
def assistant(app):
    stub = StubAssistant()
    app.state.assistant = stub
    return stub


def _login(app, username: str, *, role: str = "enterprise", enterprise_id=None) -> TestClient:
    accounts = app.state.accounts
    accounts.seed_user(username, role=role, enterprise_id=enterprise_id)
    client = TestClient(app, headers={"Origin": ORIGIN})
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return client


def _send(client: TestClient, text: str, *, message_id: str = "c1"):
    return client.post(
        "/api/v1/assistant/messages",
        json={"clientMessageId": message_id, "text": text},
    )


def test_an_amount_without_a_year_asks_for_it(app, assistant):
    client = _login(app, "assistant.clarify")

    response = _send(client, "研发费用 12 万元")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "clarification"
    assert "年度" in body["text"]
    assert body["questions"] == ["研发费用属于哪个年度？"]


def test_complete_information_without_mention_only_acknowledges(app, assistant):
    client = _login(app, "assistant.reply")

    response = _send(client, "2026 年研发费用 12 万元，营业收入 300 万元")

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "reply"
    assert "已记录" in body["text"]
    assert body["items"] == []


def test_mention_without_any_enterprise_guides_to_profile_page(app, assistant):
    """`reviewer.demo` 这类没绑企业的账号：给引导，不报错、不出草稿。"""

    client = _login(app, "assistant.unbound")
    _send(client, "2026 年研发费用 12 万元", message_id="c1")

    response = _send(client, "@惠说惠做", message_id="c2")

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "reply"
    assert "企业画像" in body["text"]
    assert body["items"] == []


def test_mention_produces_a_draft_and_uses_the_profile_current_value(app, assistant):
    enterprise_id = uuid4()
    client = _login(app, "assistant.draft", enterprise_id=enterprise_id)

    # 画像读取换成替身：只要有一条同 (key, 期间) 的事实即可
    app.state.repository.get_enterprise = lambda _id: SimpleNamespace(
        facts=[
            SimpleNamespace(
                key="rdExpense",
                value="100000.00",
                period=SimpleNamespace(start_date=__import__("datetime").date(2026, 1, 1)),
            )
        ]
    )
    _send(client, "2026 年研发费用 12 万元", message_id="c1")

    response = _send(client, "@惠说惠做", message_id="c2")

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "profile_draft"
    [item] = body["items"]
    assert item["key"] == "rdExpense"
    assert item["label"] == "研发费用"
    assert item["currentValue"] == "100000.00"
    assert item["value"] == "120000.00"
    assert item["evidence"][0]["messageId"] == "c1"


def test_session_round_trip_and_reset(app, assistant):
    client = _login(app, "assistant.session")
    _send(client, "研发费用 12 万元")

    listing = client.get("/api/v1/assistant/session")
    assert listing.status_code == 200
    assert len(listing.json()["messages"]) == 2

    assert client.post("/api/v1/assistant/session/reset").status_code == 204
    assert assistant.reset_calls == 1
    assert client.get("/api/v1/assistant/session").json()["messages"] == []


def test_the_csrf_header_is_required(app, assistant):
    client = _login(app, "assistant.csrf")
    client.headers.pop("X-CSRF-Token")

    assert _send(client, "研发费用 12 万元").status_code == 403


def test_upload_accepts_txt_and_indexes_the_text(app, assistant):
    client = _login(app, "assistant.upload")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("财报.txt", "2027 年研发费用 50 万元".encode(), "text/plain")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "text"
    assert body["charCount"] == len("2027 年研发费用 50 万元")


def test_upload_rejects_other_formats_with_a_clear_reason(app, assistant):
    client = _login(app, "assistant.format")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("说明.docx", b"PK\x03\x04", "application/vnd.ms-word")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert "TXT" in response.json()["error"]["message"]


def test_upload_of_an_image_reports_that_ocr_is_not_enabled(app, assistant):
    client = _login(app, "assistant.image")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("营业执照.png", b"\x89PNG\r\n", "image/png")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OCR_UNAVAILABLE"


def test_a_message_must_carry_text_or_files(app, assistant):
    client = _login(app, "assistant.empty")

    response = client.post(
        "/api/v1/assistant/messages", json={"clientMessageId": "c1"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


class StubOcr:
    def __init__(self, *, text="", kind=None):
        self.text = text
        self.kind = kind

    def recognize(self, image):
        from app.integrations.ocr import OcrError, OcrResult

        if self.kind is not None:
            raise OcrError(self.kind)
        return OcrResult(text=self.text)


def test_an_image_is_recognised_when_ocr_is_configured(app, assistant):
    from app.integrations.ocr import OcrResult

    app.state.ocr = type("C", (), {"recognize": lambda self, image: OcrResult(text="深圳市某某科技有限公司")})()
    client = _login(app, "assistant.image.ok")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("营业执照.png", b"\x89PNG\r\n", "image/png")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "image"
    assert body["charCount"] == len("深圳市某某科技有限公司")


def test_an_image_without_recognisable_text_is_a_clear_422(app, assistant):
    app.state.ocr = StubOcr(kind="no_text")
    client = _login(app, "assistant.image.empty")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("空白.png", b"\x89PNG\r\n", "image/png")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OCR_NO_TEXT"


def test_an_ocr_outage_is_a_503_not_a_fake_result(app, assistant):
    app.state.ocr = StubOcr(kind="unavailable")
    client = _login(app, "assistant.image.down")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("扫描件.png", b"\x89PNG\r\n", "image/png")},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"


def test_a_scanned_pdf_points_the_user_to_image_upload(app, assistant):
    """本机没有 PDF 渲染器：扫描版 PDF 不假装能 OCR，而是明确让用户改传图片。"""

    client = _login(app, "assistant.pdf.scanned")
    # 最小可解析的空页 PDF（无文本层）——用 pypdf 生成，避免塞二进制样本
    from pypdf import PdfWriter
    import io as _io

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = _io.BytesIO()
    writer.write(buffer)

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("扫描件.pdf", buffer.getvalue(), "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "OCR_UNAVAILABLE"
    assert "图片" in response.json()["error"]["message"]


def test_scanned_pdf_pages_are_ocr_ed_when_a_renderer_is_present(app, assistant, monkeypatch):
    """有渲染组件 + 配了 OCR 时，扫描页逐页识别并标记来源为 OCR。"""

    import io as _io
    from pypdf import PdfWriter

    from app.assistant import pdf_render
    from app.integrations.ocr import OcrResult

    monkeypatch.setattr(pdf_render, "render_page_png", lambda raw, index: b"\x89PNG")
    app.state.ocr = type(
        "C", (), {"recognize": lambda self, image: OcrResult(text="2026 年研发费用 120 万元")}
    )()
    client = _login(app, "assistant.pdf.ocr")

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = _io.BytesIO()
    writer.write(buffer)

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("扫描件.pdf", buffer.getvalue(), "application/pdf")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "pdf"
    assert body["charCount"] == len("2026 年研发费用 120 万元")


def test_scanned_pdf_without_renderer_explains_why(app, assistant, monkeypatch):
    """没有渲染组件时不假装识别：仍返回 422，并告诉你下一步怎么办。"""

    import io as _io
    from pypdf import PdfWriter

    from app.assistant import pdf_render
    from app.integrations.ocr import OcrResult

    def unavailable(raw, index):
        raise pdf_render.RendererUnavailable("pymupdf")

    monkeypatch.setattr(pdf_render, "render_page_png", unavailable)
    app.state.ocr = type("C", (), {"recognize": lambda self, image: OcrResult(text="x")})()
    client = _login(app, "assistant.pdf.norenderer")

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = _io.BytesIO()
    writer.write(buffer)

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("扫描件.pdf", buffer.getvalue(), "application/pdf")},
    )

    assert response.status_code == 422
    assert "图片" in response.json()["error"]["message"]


def test_the_real_renderer_turns_a_pdf_page_into_png():
    """渲染这层不只用 monkeypatch：真的用 PyMuPDF 渲染一页，拿到 PNG 字节。"""

    import io as _io

    pytest.importorskip("pymupdf")
    from pypdf import PdfWriter

    from app.assistant.pdf_render import render_page_png, renderer_available

    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = _io.BytesIO()
    writer.write(buffer)

    assert renderer_available() is True
    assert render_page_png(buffer.getvalue(), 0).startswith(bytes([0x89]) + b"PNG")
