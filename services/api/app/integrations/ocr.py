"""华为云 OCR 客户端：只做「一张图 → 一段文字」，其余都不管。

# 为什么自己签

官方 Python SDK 会带进 `huaweicloudsdkcore` + `huaweicloudsdkocr` 两个包，并要重新冻结
`requirements.lock`；而我们只需要一个 POST，用标准库按 AK/SK 签名（SDK-HMAC-SHA256）
就够，还能把传输层抽出来做离线测试。

# 边界

- 只接受图片字节（PNG/JPG/…），调用「网络图片识别」；不处理 PDF——PDF 由调用方转成单页
  图片再进来（见实施计划 §阶段四：不赌接口是否直接吃 PDF）；
- 失败一律抛 ``OcrError``，由路由映射成 503 / 422，**不把上游报错原文回给用户**（里面可能
  带 project id 或端点）；
- 只返回文字与置信度，不落盘、不写日志。

# 配置为空

``settings.ocr_enabled`` 为假时 ``build_ocr_client`` 返回 ``None``，路由据此返回
``422 OCR_UNAVAILABLE``——这是「未配置」而不是「服务不可用」。
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, unquote

#: 传输层：``(url, body, headers, timeout) -> (status, bytes)``。测试注入假实现。
Transport = Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]]

#: 单次调用超时。识别一张图通常 1–3 秒；给到 20 秒足够，又不至于把请求拖死。
TIMEOUT_SECONDS = 20.0

#: 接口路径里的产品名；换「通用文字识别」时改这里（保持一个开关，不散在代码里）。
DEFAULT_API_PATH = "web-image"


class OcrError(Exception):
    """OCR 调用的统一失败：``kind`` 只用于路由映射，不含上游原文。"""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True, slots=True)
class OcrResult:
    text: str
    #: 逐块置信度（部分接口不给），给「识别质量」留个可观测的口子。
    confidences: tuple[float, ...] = ()


def _http_post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也要读出状态码
        return int(exc.code), exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OcrError("timeout") from exc


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_uri(uri: str) -> str:
    """华为 APIG 的 canonical URI：逐段 URL 编码，**必须以 ``/`` 结尾**。

    这条看似多余的结尾斜杠是华为规范的一部分（官方 ``huaweicloudsdkcore`` 的
    ``Signer._process_canonical_uri`` 同样补斜杠）；漏掉它网关会回 401
    ``verify ak sk signature fail``。注意只影响**签名串**，实际请求路径不变。
    """

    path = "/".join(quote(segment, safe="~") for segment in unquote(uri).split("/"))
    return path if path.endswith("/") else path + "/"


def sign_request(
    *,
    ak: str,
    sk: str,
    method: str,
    host: str,
    uri: str,
    body: bytes,
    content_type: str,
    timestamp: str,
) -> dict[str, str]:
    """按华为云 AK/SK 规范生成请求头（``SDK-HMAC-SHA256``）。

    拆成独立函数是因为它可以被单测覆盖：给同样的入参必须得到同样的签名，改任一字段都要变。
    """

    canonical_headers = f"content-type:{content_type}\nhost:{host}\nx-sdk-date:{timestamp}\n"
    signed_headers = "content-type;host;x-sdk-date"
    canonical_request = "\n".join(
        [method, _canonical_uri(uri), "", canonical_headers, signed_headers, _sha256_hex(body)]
    )
    string_to_sign = "\n".join(["SDK-HMAC-SHA256", timestamp, _sha256_hex(canonical_request.encode())])
    signature = hmac.new(sk.encode(), string_to_sign.encode(), hashlib.sha256).hexdigest()
    return {
        "Content-Type": content_type,
        "Host": host,
        "X-Sdk-Date": timestamp,
        "Authorization": (
            f"SDK-HMAC-SHA256 Access={ak}, SignedHeaders={signed_headers}, Signature={signature}"
        ),
    }


class OcrClient:
    """一张图一次调用；``api`` 决定走哪个识别接口（默认网络图片识别）。"""

    def __init__(
        self,
        *,
        endpoint: str,
        project_id: str,
        ak: str,
        sk: str,
        api: str = DEFAULT_API_PATH,
        transport: Transport | None = None,
        timeout: float = TIMEOUT_SECONDS,
        now: Callable[[], datetime.datetime] | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._project_id = project_id
        self._ak = ak
        self._sk = sk
        self._api = api
        self._transport = transport or _http_post
        self._timeout = timeout
        self._now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))

    def recognize(self, image: bytes) -> OcrResult:
        if not image:
            raise OcrError("empty")
        payload = json.dumps({"image": base64.b64encode(image).decode()}).encode()
        uri = f"/v2/{self._project_id}/ocr/{self._api}"
        host = self._endpoint
        timestamp = self._now().strftime("%Y%m%dT%H%M%SZ")
        headers = sign_request(
            ak=self._ak,
            sk=self._sk,
            method="POST",
            host=host,
            uri=uri,
            body=payload,
            content_type="application/json",
            timestamp=timestamp,
        )

        try:
            status, raw = self._transport(f"https://{host}{uri}", payload, headers, self._timeout)
        except OcrError:
            raise
        except Exception:  # noqa: BLE001 - 传输层异常统一成 timeout，不泄露细节
            raise OcrError("timeout") from None

        if status == 429:
            raise OcrError("rate_limited")
        if 400 <= status < 500:
            raise OcrError("rejected")
        if status >= 500 or status != 200:
            raise OcrError("unavailable")

        try:
            body = json.loads(raw)
        except ValueError:
            raise OcrError("invalid_output") from None

        result = body.get("result") or {}
        blocks = [item for item in (result.get("words_block_list") or []) if isinstance(item, dict)]
        # 真实回包（``web-image``）只有 ``words_block_list``，没有聚合好的 ``text``；
        # 文档里的 ``text`` 并非所有接口都给，所以两种都认，按行拼回。
        text = str(result.get("text") or "").strip()
        if not text:
            text = "\n".join(
                word
                for word in (str(item.get("words") or "").strip() for item in blocks)
                if word
            )
        confidences = tuple(
            float(item["confidence"])
            for item in blocks
            if isinstance(item.get("confidence"), (int, float))
        )
        if not text:
            raise OcrError("no_text")
        return OcrResult(text=text, confidences=confidences)


def build_ocr_client(settings) -> OcrClient | None:
    """按配置构造；四项缺任一项返回 ``None``（= 未启用），不抛错。"""

    if not all(
        [settings.ocr_endpoint, settings.ocr_project_id, settings.ocr_ak, settings.ocr_sk]
    ):
        return None
    return OcrClient(
        endpoint=settings.ocr_endpoint,
        project_id=settings.ocr_project_id,
        ak=settings.ocr_ak,
        sk=settings.ocr_sk,
    )
