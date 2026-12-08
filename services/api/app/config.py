"""Environment configuration loading and mode-based validation.

Load order: real environment variables win, then ``huice/.env`` when present.
Missing or invalid values fail startup by naming the variable only; values are
never echoed, logged, or included in error messages.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

#: 服务自报的契约版本，供 ``GET /api/v1/health`` 与 FastAPI 的 ``info.version`` 使用。
#: **必须等于 ``contracts/openapi.yaml`` 的 ``info.version``**：它曾停在 rc.3，而契约
#: 已经走到 rc.5，健康检查于是对外报了一个不存在的版本。``tests/test_openapi_alignment.py``
#: 里有一条用例把两者锁死，改动任意一侧都会转红。
APP_VERSION = "1.6.0-rc.1"

REPO_ROOT = Path(__file__).resolve().parents[3]

APP_ENVS = ("local", "demo")
MODEL_MODES = ("fixture", "deepseek")
OBJECT_STORE_MODES = ("local", "obs")
DEMO_ACCESS_MODES = ("local", "restricted")
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")

MIN_ADMIN_TOKEN_LENGTH = 16
MIN_DEMO_SESSION_SECRET_LENGTH = 32
MIN_REVIEWER_SIGNUP_KEY_LENGTH = 16

#: E1 会话策略初始值（#55 draft.4 / #54 D1.4）。写进正式契约后冻结，改动属契约变更。
DEFAULT_SESSION_TTL_HOURS = 12
DEFAULT_SESSION_IDLE_MINUTES = 30
DEFAULT_DEMO_SESSION_QUOTA = 20

#: E3 B2 运行生命周期（D5）。上限是**部署参数**，不是业务口径：2 小时覆盖 deepseek
#: 抽取加规则评估的长尾，实际取值按部署调整。中断扫描每小时一次——只在启动时扫一次，
#: 「重启时还没超时、之后才超时」的行会一直停在 running。
DEFAULT_RUN_MAX_DURATION_SECONDS = 7200
DEFAULT_RUN_INTERRUPT_SCAN_SECONDS = 3600
#: 运行生命周期的**契约可见行为**默认关闭（M2 在 PR #75 复审里点名）：
#: 打开后 (a) 中断扫描才会产生 ``interrupted``，(b) API-12 才会对未成功的 run 返回
#: 409 ``RUN_NOT_COMPLETED``。两者都是新契约行为，必须与契约 ``1.3.0-rc.1`` 和前端
#: 类型同窗发布，不允许后端单边先行；关闭时保持既有行为。
DEFAULT_RUN_LIFECYCLE_CONTRACT_ENABLED = False
#: 采集起点补记的重试间隔（秒）。启动时库不可用不挡服务，恢复后自动补记。
DEFAULT_RUN_LIFECYCLE_START_RETRY_SECONDS = 60
#: 成功写入后周期性重校准的间隔（秒）：后提交的更早 T1 会在下一轮把起点向前挪。
DEFAULT_RUN_LIFECYCLE_START_RECALIBRATE_SECONDS = 600
#: 采集生命周期日志目录（#77 的主机事件日志）。指标读侧用它核验覆盖证据；
#: 目录未配置、不存在或无文件时降级为 partial（NO_JOURNAL），而不是假装精确。
DEFAULT_COLLECTION_JOURNAL_DIR = "/var/lib/huice"


class ConfigError(RuntimeError):
    """Raised when the process cannot start because configuration is invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    app_env: str = "local"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    database_url: str = ""
    redis_url: str = ""
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5173",)
    model_mode: str = "fixture"
    object_store_mode: str = "local"
    local_object_dir: str = ".local-objects"
    admin_token: str = ""
    demo_access_mode: str = "local"
    demo_session_secret: str = ""
    deepseek_base_url: str = ""
    deepseek_model: str = ""
    deepseek_api_key: str = ""
    obs_bucket: str = ""
    obs_endpoint: str = ""
    obs_ak: str = ""
    #: OCR（惠说惠做的图片/扫描件识别）；四项全为空表示未启用。
    ocr_endpoint: str = ""
    ocr_project_id: str = ""
    ocr_ak: str = ""
    ocr_sk: str = ""
    obs_sk: str = ""
    #: 注册/登录写请求必须与此同源（#54 D1.6）。空串时取 CORS_ORIGINS 的第一项。
    public_origin: str = ""
    #: 审核员注册密钥；与 ADMIN_TOKEN 分开、可轮换、不进日志。未配置时审核员注册一律 403。
    reviewer_signup_key: str = ""
    session_ttl_hours: int = DEFAULT_SESSION_TTL_HOURS
    session_idle_minutes: int = DEFAULT_SESSION_IDLE_MINUTES
    demo_session_quota: int = DEFAULT_DEMO_SESSION_QUOTA
    run_max_duration_seconds: int = DEFAULT_RUN_MAX_DURATION_SECONDS
    run_interrupt_scan_seconds: int = DEFAULT_RUN_INTERRUPT_SCAN_SECONDS
    run_lifecycle_contract_enabled: bool = DEFAULT_RUN_LIFECYCLE_CONTRACT_ENABLED
    run_lifecycle_start_retry_seconds: int = DEFAULT_RUN_LIFECYCLE_START_RETRY_SECONDS
    run_lifecycle_start_recalibrate_seconds: int = (
        DEFAULT_RUN_LIFECYCLE_START_RECALIBRATE_SECONDS
    )
    #: 空串按「无证据」处理（NO_JOURNAL），不会直接返回 precise。
    collection_journal_dir: str = DEFAULT_COLLECTION_JOURNAL_DIR

    @property
    def effective_public_origin(self) -> str:
        """Origin 校验用的源：显式配置优先，否则取第一个允许的跨域源。"""
        return self.public_origin or (self.cors_origins[0] if self.cors_origins else "")

    @property
    def local_object_path(self) -> Path:
        path = Path(self.local_object_dir)
        return path if path.is_absolute() else REPO_ROOT / path

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        if environ is None:
            env_file = REPO_ROOT / ".env"
            if env_file.is_file():
                load_dotenv(env_file, override=False)
            env = os.environ

        problems: list[str] = []

        app_env = _text(env, "APP_ENV", "local")
        if app_env not in APP_ENVS:
            problems.append("APP_ENV")

        api_host = _text(env, "API_HOST", "127.0.0.1")
        if app_env == "local" and api_host not in LOOPBACK_HOSTS:
            problems.append("API_HOST")

        api_port = 8000
        raw_port = _text(env, "API_PORT", "8000")
        try:
            api_port = int(raw_port)
            if not 1 <= api_port <= 65535:
                problems.append("API_PORT")
        except ValueError:
            problems.append("API_PORT")

        database_url = _text(env, "DATABASE_URL", "")
        if not _is_postgres_url(database_url):
            problems.append("DATABASE_URL")

        redis_url = _text(env, "REDIS_URL", "")
        if redis_url and not redis_url.startswith(("redis://", "rediss://")):
            problems.append("REDIS_URL")

        cors_origins = _parse_origins(_text(env, "CORS_ORIGINS", "http://127.0.0.1:5173"))
        if not cors_origins:
            problems.append("CORS_ORIGINS")

        model_mode = _text(env, "MODEL_MODE", "fixture")
        if model_mode not in MODEL_MODES:
            problems.append("MODEL_MODE")

        object_store_mode = _text(env, "OBJECT_STORE_MODE", "local")
        if object_store_mode not in OBJECT_STORE_MODES:
            problems.append("OBJECT_STORE_MODE")

        local_object_dir = _text(env, "LOCAL_OBJECT_DIR", ".local-objects")
        if object_store_mode == "local" and not local_object_dir:
            problems.append("LOCAL_OBJECT_DIR")

        admin_token = _text(env, "ADMIN_TOKEN", "")
        if len(admin_token) < MIN_ADMIN_TOKEN_LENGTH:
            problems.append("ADMIN_TOKEN")

        demo_access_mode = _text(env, "DEMO_ACCESS_MODE", "local")
        if demo_access_mode not in DEMO_ACCESS_MODES:
            problems.append("DEMO_ACCESS_MODE")
        elif app_env == "demo" and demo_access_mode != "restricted":
            problems.append("DEMO_ACCESS_MODE")
        elif app_env == "local" and demo_access_mode != "local":
            problems.append("DEMO_ACCESS_MODE")

        # 演示会话密钥与后台 Bearer 令牌必须是两个独立机密：否则持有 ADMIN_TOKEN 的人
        # 可以自行签发会话，绕过网关门禁这一层（M2 二审 P1）。仅检查长度不够——两个值
        # 取同一个字符串时，耦合会原样回来，所以这里强制要求不同（M2 复审）。
        demo_session_secret = _text(env, "DEMO_SESSION_SECRET", "")
        if demo_session_secret and demo_session_secret == admin_token:
            problems.append("DEMO_SESSION_SECRET")
        if demo_access_mode == "restricted" and len(
            demo_session_secret
        ) < MIN_DEMO_SESSION_SECRET_LENGTH:
            problems.append("DEMO_SESSION_SECRET")

        # E1：注册/登录的 Origin 校验源。留空时取 CORS_ORIGINS 第一项（本机开发常见情形），
        # 显式配置时必须是一个规范的源（scheme + host，不带路径与查询）。
        public_origin = _text(env, "PUBLIC_ORIGIN", "")
        if public_origin and not _is_origin(public_origin):
            problems.append("PUBLIC_ORIGIN")

        # 审核员注册密钥：与 ADMIN_TOKEN 分开、可轮换。未配置时审核员注册一律 403
        # （与「密钥错误」同一个响应，不回显部署是否配置了它）。
        reviewer_signup_key = _text(env, "REVIEWER_SIGNUP_KEY", "")
        if reviewer_signup_key and not (
            len(reviewer_signup_key) >= MIN_REVIEWER_SIGNUP_KEY_LENGTH
        ):
            problems.append("REVIEWER_SIGNUP_KEY")
        if reviewer_signup_key and reviewer_signup_key == admin_token:
            problems.append("REVIEWER_SIGNUP_KEY")

        session_ttl_hours = _positive_int(
            env, "SESSION_TTL_HOURS", DEFAULT_SESSION_TTL_HOURS, problems
        )
        session_idle_minutes = _positive_int(
            env, "SESSION_IDLE_MINUTES", DEFAULT_SESSION_IDLE_MINUTES, problems
        )
        demo_session_quota = _positive_int(
            env, "DEMO_SESSION_QUOTA", DEFAULT_DEMO_SESSION_QUOTA, problems
        )
        run_max_duration_seconds = _positive_int(
            env, "RUN_MAX_DURATION_SECONDS", DEFAULT_RUN_MAX_DURATION_SECONDS, problems
        )
        run_interrupt_scan_seconds = _positive_int(
            env, "RUN_INTERRUPT_SCAN_SECONDS", DEFAULT_RUN_INTERRUPT_SCAN_SECONDS, problems
        )
        run_lifecycle_contract_enabled = _flag(
            env, "RUN_LIFECYCLE_CONTRACT_ENABLED", DEFAULT_RUN_LIFECYCLE_CONTRACT_ENABLED, problems
        )
        run_lifecycle_start_retry_seconds = _positive_int(
            env, "RUN_LIFECYCLE_START_RETRY_SECONDS", DEFAULT_RUN_LIFECYCLE_START_RETRY_SECONDS, problems
        )
        run_lifecycle_start_recalibrate_seconds = _positive_int(
            env,
            "RUN_LIFECYCLE_START_RECALIBRATE_SECONDS",
            DEFAULT_RUN_LIFECYCLE_START_RECALIBRATE_SECONDS,
            problems,
        )
        collection_journal_dir = _text(
            env, "COLLECTION_JOURNAL_DIR", DEFAULT_COLLECTION_JOURNAL_DIR
        )

        deepseek_base_url = _text(env, "DEEPSEEK_BASE_URL", "")
        deepseek_model = _text(env, "DEEPSEEK_MODEL", "")
        deepseek_api_key = _text(env, "DEEPSEEK_API_KEY", "")
        if model_mode == "deepseek":
            for name, value in (
                ("DEEPSEEK_BASE_URL", deepseek_base_url),
                ("DEEPSEEK_MODEL", deepseek_model),
                ("DEEPSEEK_API_KEY", deepseek_api_key),
            ):
                if not value:
                    problems.append(name)
            if deepseek_base_url and not _is_https_or_http_url(deepseek_base_url):
                problems.append("DEEPSEEK_BASE_URL")

        # OCR 四项要么全配、要么全空：只配一半是最常见的配置事故，启动时按名字报出来，
        # 不要让它在第一次上传图片时变成 503。
        ocr_endpoint = _text(env, "OCR_ENDPOINT", "")
        ocr_project_id = _text(env, "OCR_PROJECT_ID", "")
        ocr_ak = _text(env, "OCR_AK", "")
        ocr_sk = _text(env, "OCR_SK", "")
        ocr_values = (ocr_endpoint, ocr_project_id, ocr_ak, ocr_sk)
        if any(ocr_values) and not all(ocr_values):
            problems.append("OCR_ENDPOINT/OCR_PROJECT_ID/OCR_AK/OCR_SK")

        obs_bucket = _text(env, "OBS_BUCKET", "")
        obs_endpoint = _text(env, "OBS_ENDPOINT", "")
        obs_ak = _text(env, "OBS_AK", "")
        obs_sk = _text(env, "OBS_SK", "")
        if object_store_mode == "obs":
            for name, value in (
                ("OBS_BUCKET", obs_bucket),
                ("OBS_ENDPOINT", obs_endpoint),
                ("OBS_AK", obs_ak),
                ("OBS_SK", obs_sk),
            ):
                if not value:
                    problems.append(name)

        if problems:
            unique = list(dict.fromkeys(problems))
            raise ConfigError(
                "启动失败，以下环境变量缺失或取值不合法（只列出变量名）：" + "、".join(unique)
            )

        return cls(
            app_env=app_env,
            api_host=api_host,
            api_port=api_port,
            database_url=database_url,
            redis_url=redis_url,
            cors_origins=cors_origins,
            model_mode=model_mode,
            object_store_mode=object_store_mode,
            local_object_dir=local_object_dir,
            admin_token=admin_token,
            demo_access_mode=demo_access_mode,
            demo_session_secret=demo_session_secret,
            deepseek_base_url=deepseek_base_url,
            deepseek_model=deepseek_model,
            deepseek_api_key=deepseek_api_key,
            obs_bucket=obs_bucket,
            obs_endpoint=obs_endpoint,
            obs_ak=obs_ak,
            ocr_endpoint=ocr_endpoint,
            ocr_project_id=ocr_project_id,
            ocr_ak=ocr_ak,
            ocr_sk=ocr_sk,
            obs_sk=obs_sk,
            public_origin=public_origin,
            reviewer_signup_key=reviewer_signup_key,
            session_ttl_hours=session_ttl_hours,
            session_idle_minutes=session_idle_minutes,
            demo_session_quota=demo_session_quota,
            run_max_duration_seconds=run_max_duration_seconds,
            run_interrupt_scan_seconds=run_interrupt_scan_seconds,
            run_lifecycle_contract_enabled=run_lifecycle_contract_enabled,
            run_lifecycle_start_retry_seconds=run_lifecycle_start_retry_seconds,
            run_lifecycle_start_recalibrate_seconds=run_lifecycle_start_recalibrate_seconds,
            collection_journal_dir=collection_journal_dir,
        )


def cursor_secret(settings: "Settings") -> str:
    """分页游标的签名键：从 ``ADMIN_TOKEN`` 派生，不新增一个需要保管的机密。

    发现 CLI 与 API 进程必须算出**同一个**值，否则两边签发的游标互不认。
    """

    import hashlib

    return hashlib.sha256(f"huice-cursor:{settings.admin_token}".encode("utf-8")).hexdigest()


def _text(env: dict[str, str], name: str, default: str) -> str:
    value = env.get(name)
    if value is None:
        return default
    return value.strip()


def _is_https_or_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def _positive_int(
    env: dict[str, str], name: str, default: int, problems: list[str]
) -> int:
    """读一个正整数开关；非数字、0 或负数都记为「变量不合法」，只报变量名。"""
    raw = _text(env, name, str(default))
    try:
        value = int(raw)
    except ValueError:
        problems.append(name)
        return default
    if value <= 0:
        problems.append(name)
        return default
    return value


def _flag(env: dict[str, str], name: str, default: bool, problems: list[str]) -> bool:
    """读一个布尔开关：只认 1/0/true/false，其余记为「变量不合法」，只报变量名。"""

    raw = _text(env, name, "1" if default else "0").strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    problems.append(name)
    return default


def _is_origin(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.netloc)
        and parsed.path in ("", "/")
        and not parsed.query
        and not parsed.fragment
        and value != "*"
    )


def _is_postgres_url(value: str) -> bool:
    if not value.startswith(("postgresql://", "postgres://")):
        return False
    parsed = urlparse(value)
    return bool(parsed.hostname)


def _parse_origins(raw: str) -> tuple[str, ...]:
    origins: list[str] = []
    for part in raw.split(","):
        origin = part.strip()
        if not origin:
            continue
        if origin == "*":
            return ()
        parsed = urlparse(origin)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return ()
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return ()
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)
