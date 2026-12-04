"""华为云 OCR 客户端：签名、结果解析与失败映射（不联网）。

传输层用假实现：真实调用要等北京四的四项配置，这里只保证「请求长得对、失败分得清」。
"""

from __future__ import annotations

import datetime
import json
from types import SimpleNamespace

import pytest

from app.integrations.ocr import (
    OcrClient,
    OcrError,
    build_ocr_client,
    sign_request,
)

FIXED_NOW = datetime.datetime(2026, 12, 2, 8, 0, 0, tzinfo=datetime.timezone.utc)


def _client(transport) -> OcrClient:
    return OcrClient(
        endpoint="ocr.cn-north-4.myhuaweicloud.com",
        project_id="0123456789abcdef0123456789abcdef",
        ak="AK-DEMO",
        sk="SK-DEMO",
        transport=transport,
        now=lambda: FIXED_NOW,
    )


def test_signature_is_deterministic_and_field_sensitive():
    headers = sign_request(
        ak="AK",
        sk="SK",
        method="POST",
        host="ocr.cn-north-4.myhuaweicloud.com",
        uri="/v2/p/ocr/web-image",
        body=b'{"image":"AAAA"}',
        content_type="application/json",
        timestamp="20261202T080000Z",
    )

    assert headers["X-Sdk-Date"] == "20261202T080000Z"
    assert headers["Authorization"].startswith(
        "SDK-HMAC-SHA256 Access=AK, SignedHeaders=content-type;host;x-sdk-date, Signature="
    )
    signature = headers["Authorization"].rsplit("Signature=", 1)[1]
    assert len(signature) == 64 and signature == signature.lower()

    changed = sign_request(
        ak="AK",
        sk="SK",
        method="POST",
        host="ocr.cn-north-4.myhuaweicloud.com",
        uri="/v2/p/ocr/web-image",
        body=b'{"image":"BBBB"}',  # 只改请求体
        content_type="application/json",
        timestamp="20261202T080000Z",
    )
    assert changed["Authorization"] != headers["Authorization"]


#: 用华为官方 ``huaweicloudsdkcore`` 的 ``Signer`` 对下列同一入参算出的签名（离线对照）。
#: 它特别容易踩的点：canonical URI 结尾的 ``/``。
OFFICIAL_VECTOR = {
    "ak": "HPUATESTAK0123456789",
    "sk": "sk01234567890123456789012345678901234567",
    "host": "ocr.cn-north-4.myhuaweicloud.com",
    "uri": "/v2/11111111111111111111111111111111/ocr/web-image",
    "body": b'{"image": "aGVsbG8="}',
    "timestamp": "20261204T030405Z",
    "signature": "d984a1dfddc6d0e62d5a88469147f42adf31d31d8af4cac048456c83d176c064",
}


@pytest.mark.parametrize("uri_suffix", ["", "/"])  # 结尾有没有斜杠结果都一样
def test_the_signature_matches_the_official_sdk_vector(uri_suffix):
    headers = sign_request(
        ak=OFFICIAL_VECTOR["ak"],
        sk=OFFICIAL_VECTOR["sk"],
        method="POST",
        host=OFFICIAL_VECTOR["host"],
        uri=OFFICIAL_VECTOR["uri"] + uri_suffix,
        body=OFFICIAL_VECTOR["body"],
        content_type="application/json",
        timestamp=OFFICIAL_VECTOR["timestamp"],
    )

    assert headers["Authorization"].rsplit("Signature=", 1)[1] == OFFICIAL_VECTOR["signature"]


def test_the_request_path_sent_upstream_has_no_added_slash():
    seen: dict = {}

    def transport(url, body, headers, timeout):
        seen["url"] = url
        return 200, b'{"result":{"text":"ok"}}'

    _client(transport).recognize(b"\x89PNG")

    assert seen["url"].endswith("/ocr/web-image")


def test_words_blocks_are_joined_when_the_response_has_no_text_field():
    """真实 ``web-image`` 回包只有 ``words_block_list``，没有 ``text``。"""

    def transport(*args):
        return 200, json.dumps(
            {
                "result": {
                    "words_block_count": 2,
                    "words_block_list": [
                        {"words": "2026年研发费用", "confidence": 0.99},
                        {"words": "120万元", "confidence": 0.95},
                    ],
                }
            }
        ).encode()

    result = _client(transport).recognize(b"\x89PNG")

    assert result.text == "2026年研发费用\n120万元"
    assert result.confidences == (0.99, 0.95)


def test_a_successful_call_returns_text_and_confidences():
    seen: dict = {}

    def transport(url, body, headers, timeout):
        seen["url"] = url
        seen["payload"] = json.loads(body)
        seen["headers"] = headers
        return 200, json.dumps(
            {
                "result": {
                    "text": "深圳市某某科技有限公司",
                    "words_block_list": [{"words": "深圳市", "confidence": 0.98}],
                }
            }
        ).encode()

    result = _client(transport).recognize(b"\x89PNG")

    assert result.text == "深圳市某某科技有限公司"
    assert result.confidences == (0.98,)
    assert seen["url"] == (
        "https://ocr.cn-north-4.myhuaweicloud.com/v2/0123456789abcdef0123456789abcdef/ocr/web-image"
    )
    assert "image" in seen["payload"]  # base64 已编码
    assert seen["headers"]["Authorization"].startswith("SDK-HMAC-SHA256")


@pytest.mark.parametrize(
    ("status", "raw", "kind"),
    [
        (429, b"{}", "rate_limited"),
        (401, b"{}", "rejected"),
        (503, b"{}", "unavailable"),
        (200, b"not-json", "invalid_output"),
        (200, b'{"result":{"text":""}}', "no_text"),
    ],
)
def test_failures_map_to_distinct_kinds(status, raw, kind):
    client = _client(lambda *args: (status, raw))

    with pytest.raises(OcrError) as caught:
        client.recognize(b"\x89PNG")

    assert caught.value.kind == kind


def test_a_transport_exception_becomes_a_timeout_kind():
    def transport(*args):
        raise OSError("boom")

    with pytest.raises(OcrError) as caught:
        _client(transport).recognize(b"\x89PNG")

    assert caught.value.kind == "timeout"


def test_an_empty_image_never_calls_the_transport():
    def transport(*args):  # pragma: no cover - 不应被调用
        raise AssertionError("不应发起调用")

    with pytest.raises(OcrError) as caught:
        _client(transport).recognize(b"")

    assert caught.value.kind == "empty"


def test_the_client_is_only_built_when_all_four_values_exist():
    complete = SimpleNamespace(
        ocr_endpoint="ocr.cn-north-4.myhuaweicloud.com",
        ocr_project_id="p",
        ocr_ak="ak",
        ocr_sk="sk",
    )
    partial = SimpleNamespace(
        ocr_endpoint="ocr.cn-north-4.myhuaweicloud.com",
        ocr_project_id="p",
        ocr_ak="",
        ocr_sk="",
    )

    assert build_ocr_client(complete) is not None
    assert build_ocr_client(partial) is None
