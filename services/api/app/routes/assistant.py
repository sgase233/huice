"""惠说惠做的 HTTP 接口：对话、会话、上传。

三条口径写在最前面，免得后来改代码时走样：

1. **会话是服务端状态**（一账号一份），刷新后能继续；「新建对话」清空会话与上传文本，
   但**不动画像**；
2. **上传只收 TXT / PDF / 图片**；图片未配置 OCR 时明确报 ``422 OCR_UNAVAILABLE``，
   不假装识别；
3. **草稿不落库**：只作为响应返回，保存走批量事实接口（本轮：``PATCH /enterprises/{id}/facts``）。
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response, UploadFile

from ..assistant.service import ConversationMessage, FilePage, build_reply, wants_summary
from ..domain.fact_labels import label_of
from ..errors import ApiProblem
from ..integrations.ocr import OcrError
from ..identity import require_csrf, require_public_identity
from ..schemas import (
    AssistantFileInfo,
    AssistantReply,
    AssistantSendRequest,
    AssistantSession,
    AssistantSessionMessage,
)
from ..security import GatedRoute

router = APIRouter(prefix="/assistant", tags=["assistant"], route_class=GatedRoute)

#: 单个文件解码后的上限；图片另按 Base64 后 ≤ 10 MB 校验（接入 OCR 时生效）。
MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_PAGES = 50
ALLOWED_SUFFIXES = ("txt", "pdf", "png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif")
IMAGE_SUFFIXES = ("png", "jpg", "jpeg", "gif", "webp", "bmp", "heic", "heif")


def _identity(request: Request):
    identity = require_public_identity(request)
    if identity.is_user:
        require_csrf(request, identity)
    return identity


def _repository(request: Request):
    return request.app.state.assistant


def _enterprise_values(request: Request, identity) -> tuple[UUID | None, dict[tuple[str, str], Any]]:
    """取本人企业与其现成事实值，供草稿显示「原值」。"""

    enterprise_id = identity.enterprise_id
    if enterprise_id is None:
        return None, {}
    try:
        enterprise = request.app.state.repository.get_enterprise(enterprise_id)
    except ApiProblem:
        return enterprise_id, {}
    values = {
        (fact.key, fact.period.start_date.isoformat()): fact.value for fact in enterprise.facts
    }
    return enterprise_id, values


@router.post("/messages", response_model=AssistantReply, operation_id="sendAssistantMessage")
def send_message(request: Request, body: AssistantSendRequest) -> AssistantReply:
    """一轮对话：只追问 / 只回执 / 出草稿。"""

    identity = _identity(request)
    text = (body.text or "").strip()
    files = _repository(request).get_files(identity.user_id, body.file_ids)
    if not text and not files:
        raise ApiProblem(422, "VALIDATION_ERROR", "消息至少要包含文字或一个已上传的文件。")

    # 文件里的文字并入这一轮：既能被引用，也能被 @ 整理读到。
    file_text = "\n".join(item["text"] for item in files if item["text"])
    composed = "\n".join(part for part in (text, file_text) if part)
    if not composed:
        return AssistantReply(
            kind="clarification",
            text="这几个文件里没有读到文字，请把关键内容贴进对话，或换一份更清晰的扫描件。",
        )

    repository = _repository(request)
    history = repository.get_session(identity.user_id) or {"messages": []}
    messages = [ConversationMessage(id=item["id"], text=item["text"]) for item in history["messages"] if item["role"] == "user"]
    messages.append(ConversationMessage(id=body.client_message_id, text=composed))

    enterprise_id, current_values = _enterprise_values(request, identity)
    pages = [
        FilePage(
            file_id=str(item["id"]),
            name=item["file_name"],
            page=int(page.get("page", 1)),
            text=str(page.get("text") or ""),
            ocr=bool(page.get("ocr")),
        )
        for item in files
        for page in (item.get("pages") or [])
    ]
    llm_client = getattr(request.app.state, "llm", None)
    reply = build_reply(
        text=composed if not text else text,
        messages=messages,
        current_values=current_values,
        file_pages=pages,
        llm=llm_client,
    )
    if reply.usage is not None:
        # 每轮模型调用记一行账（不含原文与密钥），用于对账与限流。
        repository.record_usage(
            scope="assistant",
            user_id=identity.user_id,
            mode=reply.usage.mode,
            model=getattr(llm_client, "model_name", None),
            input_tokens=reply.usage.input_tokens,
            output_tokens=reply.usage.output_tokens,
            tokens_unknown=False,
            elapsed_ms=0,
        )

    if enterprise_id is None:
        # 未绑定企业时不生成草稿：引导去建号（第一阶段最小处理，见实施计划 §2.6）。
        if reply.kind == "profile_draft":
            reply = AssistantReply(
                kind="reply",
                text="当前账号还没有企业画像，先到『企业画像』页创建（名称、年度、地区、行业）。",
            )

    stored = [
        {
            "id": body.client_message_id,
            "role": "user",
            "text": text or "（上传了文件）",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [
                {"fileId": str(item["id"]), "name": item["file_name"]} for item in files
            ],
        },
        {
            "id": f"{body.client_message_id}-reply",
            "role": "assistant",
            "text": reply.text,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "attachments": [],
        },
    ]
    repository.append_messages(identity.user_id, new_messages=stored)
    return reply


@router.get("/session", response_model=AssistantSession, operation_id="getAssistantSession")
def get_session(request: Request) -> AssistantSession:
    identity = _identity(request)
    row = _repository(request).get_session(identity.user_id)
    messages = [] if row is None else row["messages"]
    return AssistantSession(
        messages=[AssistantSessionMessage.model_validate(item) for item in messages]
    )


@router.post("/session/reset", status_code=204, operation_id="resetAssistantSession")
def reset_session(request: Request) -> Response:
    identity = _identity(request)
    _repository(request).reset_session(identity.user_id)
    return Response(status_code=204)


@router.post("/files", response_model=AssistantFileInfo, operation_id="uploadAssistantFile")
async def upload_file(request: Request, file: UploadFile) -> AssistantFileInfo:
    """上传一份材料：TXT / PDF 直接取文本，图片走 OCR（未配置则明确报错）。"""

    identity = _identity(request)
    name = (file.filename or "未命名").strip()
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix not in ALLOWED_SUFFIXES:
        raise ApiProblem(
            422,
            "UNSUPPORTED_FILE_TYPE",
            "本期只支持 TXT、PDF 和图片文件。",
        )

    raw = await file.read()
    warnings: list[str] = []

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

        # 扫描页（没有文本层）在「有渲染组件 + 配了 OCR」时逐页识别；两者缺一就保持空页，
        # 由下面统一判断给出「另存为图片」的提示——不假装能读。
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

    file_id = _repository(request).save_file(
        identity.user_id,
        name=name,
        kind=kind,
        text=text,
        page_count=page_count,
        pages=pages,
    )
    return AssistantFileInfo(
        file_id=file_id,
        name=name,
        kind=kind,  # type: ignore[arg-type]
        page_count=page_count,
        char_count=len(text),
        warnings=warnings,
    )
