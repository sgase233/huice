"""惠说惠做的 HTTP 接口：对话、会话、上传。

四条口径写在这里，改代码时不要走样：

1. **会话是服务端状态**（一账号一份、带版本号）：重置会换版本，旧请求回来写不进新会话；
2. **附件跟着会话走**：历史消息里的附件在后续 `@惠说惠做` 时也要参与整理，
   但**每页只抽一次**——文件页与原话分开分析，避免同一条事实出现两遍；
3. **读取不校验 CSRF**：`GET /assistant/session` 只验登录身份；写接口才要 CSRF/Origin；
4. **上传只收 TXT / PDF / 图片**；图片未配置 OCR 时明确报 ``422 OCR_UNAVAILABLE``。
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response, UploadFile

from ..assistant.service import ConversationMessage, FilePage, build_reply
from ..errors import ApiProblem
from ..identity import Identity, require_csrf, require_public_identity
from ..integrations.assistant import SessionStale
from ..integrations.ocr import OcrError
from ..schemas import (
    AssistantFileInfo,
    AssistantReply,
    AssistantSendRequest,
    AssistantSession,
    AssistantSessionMessage,
)
from ..security import GatedRoute

router = APIRouter(prefix="/assistant", tags=["assistant"], route_class=GatedRoute)

MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_PAGES = 50
MAX_FILES_PER_MESSAGE = 5
ALLOWED_SUFFIXES = ("txt", "pdf", "png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif")
IMAGE_SUFFIXES = ("png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif")


def _require_account(request: Request) -> Identity:
    """E4 只接受登录账号：demo 身份没有 user_id，不能进账号存储路径。"""

    identity = require_public_identity(request)
    if not identity.is_user:
        raise ApiProblem(403, "ROLE_FORBIDDEN", "请使用已登录账号使用惠说惠做。")
    return identity


def _identity_read(request: Request) -> Identity:
    """读取类接口：只验登录身份，**不要求 CSRF**（GET 不该带写请求的令牌）。"""

    return _require_account(request)


def _identity_write(request: Request) -> Identity:
    identity = _require_account(request)
    require_csrf(request, identity)
    return identity


def _repository(request: Request):
    return request.app.state.assistant


def _session_of(repository, user_id) -> tuple[str | None, list[dict[str, Any]]]:
    row = repository.get_session(user_id)
    if row is None:
        return None, []
    return str(row["session_id"]), list(row["messages"])


def _enterprise_values(request: Request, identity) -> tuple[UUID | None, dict[tuple[str, str], Any]]:
    """取本人企业与其现成事实值，供草稿显示「原值」。"""

    enterprise_id = identity.enterprise_id
    if enterprise_id is None:
        return None, {}
    try:
        enterprise = request.app.state.repository.get_enterprise(enterprise_id)
    except ApiProblem:
        return enterprise_id, {}
    return enterprise_id, {
        (fact.key, fact.period.start_date.isoformat()): fact.value for fact in enterprise.facts
    }


def _file_pages(
    files: list[dict[str, Any]], order_by_file: dict[str, int]
) -> list[FilePage]:
    """把文件页展开成候选来源，``order`` 跟随它所属的那条消息。"""

    pages: list[FilePage] = []
    for item in files:
        file_id = str(item["id"])
        order = order_by_file.get(file_id, 0)
        for page in item.get("pages") or []:
            pages.append(
                FilePage(
                    file_id=file_id,
                    name=item["file_name"],
                    page=int(page.get("page", 1)),
                    text=str(page.get("text") or ""),
                    ocr=bool(page.get("ocr")),
                    order=order,
                )
            )
    return pages


def _historical_file_ids(messages: list[dict[str, Any]]) -> list[UUID]:
    ids: list[UUID] = []
    for message in messages:
        for attachment in message.get("attachments") or []:
            try:
                ids.append(UUID(str(attachment.get("fileId"))))
            except (TypeError, ValueError):
                continue
    return ids


@router.post("/messages", response_model=AssistantReply, operation_id="sendAssistantMessage")
def send_message(request: Request, body: AssistantSendRequest) -> AssistantReply:
    """一轮对话：只追问 / 只回执 / 出草稿。"""

    identity = _identity_write(request)
    repository = _repository(request)
    text = (body.text or "").strip()
    files = repository.get_files(identity.user_id, body.file_ids)
    if not text and not files:
        raise ApiProblem(422, "VALIDATION_ERROR", "消息至少要包含文字或一个已上传的文件。")

    session_id, history = _session_of(repository, identity.user_id)

    # 历史附件也要参与整理：先发文件、下一轮再 @，材料不能丢。
    history_files = repository.get_files(identity.user_id, _historical_file_ids(history))
    all_files = {str(item["id"]): item for item in [*history_files, *files]}

    # 原话与文件页分开：文件文字不再拼进消息文本，避免同一事实被抽两遍。
    # 顺序按「全部用户轮次」编号（含只有附件的一轮），附件沿用所属轮次的编号。
    user_messages: list[ConversationMessage] = []
    #: 普通对话的上下文：用户与助手都要，否则追问「刚才第二项怎么准备」时模型不知道所指。
    conversation: list[ConversationMessage] = []
    order_by_file: dict[str, int] = {}
    position = 0
    for item in history:
        if item.get("text"):
            conversation.append(
                ConversationMessage(
                    id=str(item.get("id") or ""),
                    text=str(item["text"]),
                    role="assistant" if item.get("role") == "assistant" else "user",
                )
            )
        if item["role"] != "user":
            continue
        for attachment in item.get("attachments") or []:
            order_by_file.setdefault(str(attachment.get("fileId")), position)
        if item.get("text"):
            user_messages.append(
                ConversationMessage(id=item["id"], text=item["text"], order=position)
            )
        position += 1
    current_position = position
    for item in files:
        order_by_file.setdefault(str(item["id"]), current_position)
    if text:
        user_messages.append(
            ConversationMessage(id=body.client_message_id, text=text, order=current_position)
        )
    pages = _file_pages(list(all_files.values()), order_by_file)

    if not text and not pages:
        reply = AssistantReply(
            kind="clarification",
            text="这几个文件里没有读到文字，请把关键内容贴进对话，或换一份更清晰的扫描件。",
        )
        _persist(
            repository,
            identity,
            session_id,
            body,
            files,
            reply,
            model=getattr(getattr(request.app.state, "llm", None), "model_name", None),
        )
        return reply

    enterprise_id, current_values = _enterprise_values(request, identity)
    llm_client = getattr(request.app.state, "llm", None)
    reply = build_reply(
        text=text,
        # 只发附件时也要带历史用户消息：用户上一轮说过的年度，这一轮的附件要用上
        messages=user_messages,
        current_values=current_values,
        file_pages=pages,
        llm=llm_client,
        conversation=conversation,
        current_message_id=body.client_message_id,
        current_file_ids={str(item["id"]) for item in files},
    )
    # 只发附件、且没有读到本轮新增字段时，不要落到「模型暂不可用」的兜底话术：
    # 给一句文件回执，说明读了多少字。
    if not text and files and reply.kind == "reply" and not reply.text.startswith("已记录"):
        total_chars = sum(item["char_count"] for item in files)
        reply = AssistantReply(
            kind="reply",
            text=(
                f"已读取 {len(files)} 个文件（共 {total_chars} 字）。"
                "可以说说想补哪些信息，或直接发送 @惠说惠做 整理。"
            ),
            usage=reply.usage,
        )

    if enterprise_id is None and reply.kind == "profile_draft":
        reply = AssistantReply(
            kind="reply",
            text="当前账号还没有企业画像，先到『企业画像』页创建（名称、年度、地区、行业）。",
            usage=reply.usage,
        )

    _persist(
        repository,
        identity,
        session_id,
        body,
        files,
        reply,
        model=getattr(llm_client, "model_name", None),
    )
    return reply


def _persist(
    repository, identity, session_id, body, files, reply: AssistantReply, *, model: str | None
) -> None:
    """把这一轮写回会话；会话版本对不上（期间被重置）就报 409，不写。"""

    now = datetime.now(timezone.utc).isoformat()
    stored = [
        {
            "id": body.client_message_id,
            "role": "user",
            "text": (body.text or "").strip() or "（上传了文件）",
            "createdAt": now,
            "attachments": [
                {"fileId": str(item["id"]), "name": item["file_name"]} for item in files
            ],
        },
        {
            "id": f"{body.client_message_id}-reply",
            "role": "assistant",
            "text": reply.text,
            "createdAt": now,
            "attachments": [],
        },
    ]
    # 先记账再追加：模型调用已经发生，追加失败（会话被重置/写满）也不能漏记。
    if reply.usage is not None:
        repository.record_usage(
            scope="assistant",
            user_id=identity.user_id,
            mode=reply.usage.mode,
            model=model,
            input_tokens=reply.usage.input_tokens,
            output_tokens=reply.usage.output_tokens,
            tokens_unknown=reply.usage.tokens_unknown,
            elapsed_ms=reply.usage.elapsed_ms,
        )
    try:
        repository.append_messages(
            identity.user_id, new_messages=stored, expected_session_id=session_id
        )
    except SessionStale:
        raise ApiProblem(
            409,
            "SESSION_STALE",
            "会话已被重置，这一轮的回复没有写入。请刷新后重试。",
        ) from None


@router.get("/session", response_model=AssistantSession, operation_id="getAssistantSession")
def get_session(request: Request) -> AssistantSession:
    identity = _identity_read(request)
    _, messages = _session_of(_repository(request), identity.user_id)
    return AssistantSession(
        messages=[AssistantSessionMessage.model_validate(item) for item in messages]
    )


@router.post("/session/reset", status_code=204, operation_id="resetAssistantSession")
def reset_session(request: Request) -> Response:
    identity = _identity_write(request)
    _repository(request).reset_session(identity.user_id)
    return Response(status_code=204)


@router.post("/files", response_model=AssistantFileInfo, operation_id="uploadAssistantFile")
async def upload_file(request: Request, file: UploadFile) -> AssistantFileInfo:
    """上传一份材料：TXT / PDF 直接取文本，图片走 OCR（未配置则明确报错）。"""

    identity = _identity_write(request)
    repository = _repository(request)
    session_id, _ = _session_of(repository, identity.user_id)

    name = (file.filename or "未命名").strip()
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix not in ALLOWED_SUFFIXES:
        raise ApiProblem(422, "UNSUPPORTED_FILE_TYPE", "本期只支持 TXT、PDF 和图片文件。")

    raw = await file.read()
    warnings: list[str] = []
    pages: list[dict[str, Any]] = []


    if suffix in IMAGE_SUFFIXES:
        client = getattr(request.app.state, "ocr", None)
        if client is None:
            raise ApiProblem(
                422,
                "OCR_UNAVAILABLE",
                "当前未启用图片识别，请把图片里的文字贴进对话，或上传 TXT / PDF。",
            )
        if len(raw) * 4 // 3 > 10 * 1024 * 1024:
            raise ApiProblem(422, "VALIDATION_ERROR", "图片过大（编码后超过 10 MB）。")
        try:
            result = client.recognize(raw)
        except OcrError as error:
            if error.kind == "no_text":
                raise ApiProblem(
                    422, "OCR_NO_TEXT", "这张图里没有识别到文字，请换一张更清晰的图片。"
                ) from None
            raise ApiProblem(
                503, "DEPENDENCY_UNAVAILABLE", "图片识别服务暂时不可用，请稍后重试。"
            ) from None
        text = result.text
        page_count = 1
        pages = [{"page": 1, "text": text, "ocr": True}]
        kind = "image"
    elif suffix == "txt":
        if len(raw) > MAX_TEXT_BYTES:
            raise ApiProblem(422, "VALIDATION_ERROR", "TXT 文件不能超过 2 MB。")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ApiProblem(422, "VALIDATION_ERROR", "TXT 需要 UTF-8 编码。") from None
        page_count = 1
        pages = [{"page": 1, "text": text, "ocr": False}]
        kind = "text"
    else:
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(raw))
        except Exception:  # noqa: BLE001 - 解析失败统一成 422，不打印库的堆栈
            raise ApiProblem(422, "VALIDATION_ERROR", "PDF 解析失败，请确认文件完整。") from None
        if len(reader.pages) > MAX_PAGES:
            raise ApiProblem(422, "VALIDATION_ERROR", f"PDF 不能超过 {MAX_PAGES} 页。")
        chunks: list[str] = []
        empty_pages = 0
        for page in reader.pages:
            page_text = page.extract_text() or ""
            if not page_text.strip():
                empty_pages += 1
            chunks.append(page_text)
        page_count = len(reader.pages)
        pages = [
            {"page": index + 1, "text": chunk, "ocr": False}
            for index, chunk in enumerate(chunks)
        ]

        ocr_client = getattr(request.app.state, "ocr", None)
        if empty_pages and ocr_client is not None:
            from ..assistant.pdf_render import RendererUnavailable, render_page_png

            for index, page_info in enumerate(pages):
                if page_info["text"].strip():
                    continue
                try:
                    png = render_page_png(raw, index)
                except RendererUnavailable:
                    warnings.append("服务器未安装 PDF 渲染组件，扫描页无法识别。")
                    break
                try:
                    recognized = ocr_client.recognize(png)
                except OcrError as error:
                    warnings.append(f"第 {index + 1} 页识别失败（{error.kind}）。")
                    continue
                page_info["text"] = recognized.text
                page_info["ocr"] = True

        text = "\n".join(item["text"] for item in pages)
        kind = "pdf"
        if empty_pages:
            warnings.append(f"{empty_pages} 页没有文本层（扫描件需 OCR）。")
        if not text.strip():
            raise ApiProblem(
                422,
                "OCR_UNAVAILABLE",
                "这份 PDF 没有可复制的文字（可能是扫描件），当前也未能识别。"
                "请把相关页面另存为图片上传，或上传可直接复制文本的版本。",
            )

    # 上限按**提取后的字符数**判断：字节数会随编码浮动，字符数才是用户看到的量。
    if repository.total_chars(identity.user_id) + len(text) > 50_000:
        raise ApiProblem(422, "SESSION_FULL", "会话已达上限，请新建对话后继续。")

    try:
        file_id = repository.save_file(
            identity.user_id,
            name=name,
            kind=kind,
            text=text,
            page_count=page_count,
            pages=pages,
            expected_session_id=session_id,
        )
    except SessionStale:
        raise ApiProblem(
            409, "SESSION_STALE", "会话已被重置，这个文件没有保存。请刷新后重试。"
        ) from None
    return AssistantFileInfo(
        file_id=file_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        page_count=page_count,
        char_count=len(text),
        warnings=warnings,
    )
