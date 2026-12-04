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
        self.usage_rows: list[dict] = []
        #: 会话版本：重置会换一个，旧请求带着旧版本写回时应当被拒。
        self.session_id = str(uuid4())

    def get_session(self, user_id):
        return {
            "session_id": self.session_id,
            "messages": self.messages,
            "summary": "",
            "updated_at": None,
        }

    def append_messages(self, user_id, *, new_messages, summary=None, expected_session_id=None):
        from app.integrations.assistant import SessionStale

        if expected_session_id != self.session_id:
            raise SessionStale(self.session_id)
        self.messages.extend(new_messages)
        return self.messages

    def reset_session(self, user_id):
        self.messages = []
        self.files = {}
        self.session_id = str(uuid4())
        self.reset_calls += 1

    def record_usage(self, **row):
        self.usage_rows.append(row)

    def total_chars(self, user_id):
        return sum(len(item.get("text", "")) for item in self.messages) + sum(
            item["char_count"] for item in self.files.values()
        )

    def save_file(self, user_id, *, name, kind, text, page_count, pages=None, expected_session_id=None):
        from app.integrations.assistant import SessionStale

        if expected_session_id != self.session_id:
            raise SessionStale(self.session_id)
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


class _ChatLlm:
    """抽取一律失败，只有普通对话成功；记录每次对话提示词。"""

    mode = "deepseek"
    model_name = "deepseek-chat"

    def __init__(self) -> None:
        self.chat_prompts: list[str] = []

    def complete(self, *, system, user, max_tokens):
        if "只输出 JSON" in system:
            return SimpleNamespace(
                text="not json",
                model="deepseek-chat",
                prompt_tokens=3,
                completion_tokens=1,
                elapsed_ms=1,
            )
        self.chat_prompts.append(user)
        return SimpleNamespace(
            text="第二项是研发费用辅助账。",
            model="deepseek-chat",
            prompt_tokens=3,
            completion_tokens=3,
            elapsed_ms=1,
        )


def test_a_follow_up_question_sees_the_assistant_answer(app, assistant):
    """追问要能对上助手上一轮说了什么（M2 在 #92 复审 P1）。"""

    llm = _ChatLlm()
    app.state.llm = llm
    client = _login(app, "assistant.followup")

    first = _send(client, "我要准备什么材料？", message_id="c1")
    assert "第二项是研发费用辅助账。" in first.json()["text"]

    _send(client, "刚才你说的第二项怎么准备？", message_id="c2")

    assert "助手：第二项是研发费用辅助账。" in llm.chat_prompts[-1]
    assert "用户：我要准备什么材料？" in llm.chat_prompts[-1]
    assert "刚才你说的第二项怎么准备？" in llm.chat_prompts[-1]


def test_mention_with_a_historical_missing_year_still_asks(app, assistant):
    """用户明确要求整理时，历史里缺年度的金额仍要追问，而不是笼统引导。"""

    client = _login(app, "assistant.mention.pending")

    _send(client, "研发费用 12 万元", message_id="c1")
    response = _send(client, "@惠说惠做", message_id="c2")

    body = response.json()
    assert body["kind"] == "clarification"
    assert "年度" in body["text"]


def test_the_model_drives_the_draft_with_a_tool_call(app, assistant):
    """`@惠说惠做` 走「模型 + 工具说明书」：模型先判齐全，再调工具出草稿。"""

    from datetime import date, datetime, timezone

    payload = (
        '{"action": "build_profile_draft", "items": [{"key": "rdExpense", '
        '"value": "120000.00", "unit": "CNY", '
        '"period": {"startDate": "2026-01-01", "endDate": "2026-12-31"}, '
        '"quote": "2026年研发费用12万元"}]}'
    )

    class AgentLlm:
        mode = "deepseek"
        model_name = "deepseek-chat"

        def __init__(self) -> None:
            self.systems: list[str] = []

        def complete(self, *, system, user, max_tokens):
            self.systems.append(system)
            return SimpleNamespace(
                text=payload,
                model="deepseek-chat",
                prompt_tokens=7,
                completion_tokens=5,
                elapsed_ms=1,
            )

    llm = AgentLlm()
    app.state.llm = llm
    enterprise_id = uuid4()
    client = _login(app, "assistant.agent", enterprise_id=enterprise_id)
    app.state.repository.get_enterprise = lambda _id: SimpleNamespace(
        facts=[
            SimpleNamespace(
                key="rdExpense",
                value="100000.00",
                period=SimpleNamespace(start_date=date(2026, 1, 1)),
            )
        ]
    )
    assistant.messages.append(
        {
            "id": "m1",
            "role": "user",
            "text": "2026年研发费用12万元",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [],
        }
    )

    response = _send(client, "@惠说惠做", message_id="c2")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "profile_draft"
    [item] = body["items"]
    assert item["key"] == "rdExpense"
    assert item["value"] == "120000.00"
    assert item["currentValue"] == "100000.00"
    assert item["evidence"][0]["messageId"] == "m1"
    # 说明书确实随请求下发，账本记下这次调用
    assert "build_profile_draft" in llm.systems[-1]
    assert assistant.usage_rows[-1]["input_tokens"] == 7


def test_a_question_after_a_recorded_fact_is_answered(app, assistant):
    """先报画像信息、再提问：第二轮不能再回「已记录」（M2 在 #92 复审 P1）。"""

    llm = _ChatLlm()
    app.state.llm = llm
    client = _login(app, "assistant.after.fact")

    _send(client, "2026年研发费用12万元", message_id="c1")
    response = _send(client, "我该准备什么材料？", message_id="c2")

    body = response.json()
    assert body["kind"] == "reply"
    assert "已记录" not in body["text"]
    assert body["text"] == "第二项是研发费用辅助账。"
    # 抽取 3/1 + 对话 3/3：两次调用合并成一笔账（M2 在 #92 复审 P2）
    row = assistant.usage_rows[-1]
    assert row["input_tokens"] == 6
    assert row["output_tokens"] == 4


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
    png = render_page_png(buffer.getvalue(), 0)
    assert png.startswith(b"\x89PNG")

def test_reading_the_session_does_not_need_csrf(app, assistant):
    client = _login(app, "assistant.get.csrf")
    client.headers.pop("X-CSRF-Token")

    response = client.get("/api/v1/assistant/session")

    assert response.status_code == 200


def test_a_request_from_a_reset_session_is_rejected(app, assistant):
    """请求开始时读到的会话版本，与写入时不一致（被重置）→ 409，不写回。"""

    client = _login(app, "assistant.stale")
    assistant.get_session = lambda user_id: {
        "session_id": "old-session",
        "messages": [],
        "summary": "",
        "updated_at": None,
    }

    response = _send(client, "研发费用 12 万元")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SESSION_STALE"
    assert assistant.messages == []


def test_a_file_uploaded_in_an_earlier_turn_is_summarised_later(app, assistant):
    """先传文件、下一轮再 @：材料要参与整理，引用指向文件与页码。"""

    from datetime import datetime, timezone
    from types import SimpleNamespace

    enterprise_id = uuid4()
    client = _login(app, "assistant.attach", enterprise_id=enterprise_id)
    app.state.repository.get_enterprise = lambda _id: SimpleNamespace(facts=[])

    upload = client.post(
        "/api/v1/assistant/files",
        files={"file": ("研发.txt", "2026 年研发费用 120 万元".encode(), "text/plain")},
    )
    file_id = upload.json()["fileId"]
    assistant.messages.append(
        {
            "id": "m1",
            "role": "user",
            "text": "（上传了文件）",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [{"fileId": file_id, "name": "研发.txt"}],
        }
    )

    response = _send(client, "@惠说惠做", message_id="c2")

    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert item["key"] == "rdExpense"
    assert item["evidence"][0]["fileId"] == file_id
    assert item["evidence"][0]["page"] == 1


def test_model_usage_is_recorded_for_the_turn(app, assistant):
    from types import SimpleNamespace

    class FakeLlm:
        mode = "deepseek"
        model_name = "deepseek-chat"

        def complete(self, *, system, user, max_tokens):
            return SimpleNamespace(
                text='{"items": []}',
                model="deepseek-chat",
                prompt_tokens=12,
                completion_tokens=3,
                elapsed_ms=5,
            )

    app.state.llm = FakeLlm()
    client = _login(app, "assistant.usage")

    _send(client, "研发费用 12 万元")

    assert assistant.usage_rows
    row = assistant.usage_rows[-1]
    assert row["scope"] == "assistant"
    assert row["input_tokens"] == 12
    assert row["model"] == "deepseek-chat"

def test_a_full_session_is_reported_as_session_full(app, assistant):
    from app.errors import ApiProblem

    def full(*args, **kwargs):
        raise ApiProblem(422, "SESSION_FULL", "会话已达上限，请新建对话后继续。")

    client = _login(app, "assistant.full")
    assistant.append_messages = full

    response = _send(client, "研发费用 12 万元")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SESSION_FULL"

def test_a_demo_identity_cannot_use_the_assistant(app, assistant):
    """E4 只接受登录账号：demo 身份没有 user_id，不能进账号存储路径。"""

    import time

    from app.security import issue_demo_session
    from support import DEMO_SESSION_SECRET

    client = TestClient(app, headers={"Origin": ORIGIN})
    client.cookies.set(
        "huice_demo_session",
        issue_demo_session(DEMO_SESSION_SECRET, expires_at=int(time.time()) + 3600),
        path="/api",
    )

    response = client.post(
        "/api/v1/assistant/messages",
        json={"clientMessageId": "c1", "text": "研发费用 12 万元"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_FORBIDDEN"

def test_a_later_typed_correction_wins_over_an_earlier_upload(app, assistant):
    """先上传写有 12 万的材料，再口头更正 15 万：以更正为准，引文指向更正消息。"""

    from datetime import datetime, timezone
    from types import SimpleNamespace

    client = _login(app, "assistant.correct", enterprise_id=uuid4())
    app.state.repository.get_enterprise = lambda _id: SimpleNamespace(facts=[])

    upload = client.post(
        "/api/v1/assistant/files",
        files={"file": ("研发.txt", "2026 年研发费用 12 万元".encode(), "text/plain")},
    )
    file_id = upload.json()["fileId"]
    assistant.messages.append(
        {
            "id": "m1",
            "role": "user",
            "text": "（上传了文件）",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [{"fileId": file_id, "name": "研发.txt"}],
        }
    )

    _send(client, "更正，2026 年研发费用 15 万元", message_id="c2")
    response = _send(client, "@惠说惠做", message_id="c3")

    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert item["value"] == "150000.00"
    assert item["evidence"][0]["messageId"] == "c2"


def test_a_material_that_exceeds_the_session_cap_is_rejected(app, assistant):
    client = _login(app, "assistant.cap")

    response = client.post(
        "/api/v1/assistant/files",
        files={"file": ("长文.txt", ("研" * 60_000).encode(), "text/plain")},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SESSION_FULL"

def test_a_file_only_turn_still_uses_the_year_from_history(app, assistant):
    """用户上一轮说「2026 年」，这一轮只发附件：不能又追问年度。"""

    from datetime import datetime, timezone

    client = _login(app, "assistant.history.year")
    assistant.messages.append(
        {
            "id": "m1",
            "role": "user",
            "text": "2026年",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [],
        }
    )

    upload = client.post(
        "/api/v1/assistant/files",
        files={"file": ("研发.txt", "研发费用 12 万元".encode(), "text/plain")},
    )
    file_id = upload.json()["fileId"]

    response = client.post(
        "/api/v1/assistant/messages",
        json={"clientMessageId": "c2", "fileIds": [file_id]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "reply"
    assert "已记录" in body["text"]
    assert "年度" not in body["text"]
