"""配置加载：缺变量只报变量名，模式必填项与安全基线校验。"""

from __future__ import annotations

import pytest

from app.config import ConfigError, Settings

BASE_ENV = {
    "APP_ENV": "local",
    "API_HOST": "127.0.0.1",
    "API_PORT": "8000",
    "DATABASE_URL": "postgresql://huice:pw@127.0.0.1:5432/huice",
    "REDIS_URL": "redis://127.0.0.1:6379/0",
    "CORS_ORIGINS": "http://127.0.0.1:5173",
    "MODEL_MODE": "fixture",
    "OBJECT_STORE_MODE": "local",
    "LOCAL_OBJECT_DIR": ".local-objects",
    "ADMIN_TOKEN": "0123456789abcdef0123456789abcdef",
    "DEMO_ACCESS_MODE": "local",
}


def env(**overrides) -> dict[str, str]:
    values = dict(BASE_ENV)
    for key, value in overrides.items():
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
    return values


def error_names(exc: ConfigError) -> str:
    return str(exc)


def test_minimal_local_env_is_accepted():
    settings = Settings.from_env(env())
    assert settings.app_env == "local"
    assert settings.demo_access_mode == "local"
    assert settings.admin_token == BASE_ENV["ADMIN_TOKEN"]


def test_missing_admin_token_reports_name_only():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(ADMIN_TOKEN=None))
    message = error_names(info.value)
    assert "ADMIN_TOKEN" in message
    assert BASE_ENV["ADMIN_TOKEN"] not in message


def test_short_admin_token_is_rejected():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(ADMIN_TOKEN="short"))
    assert "ADMIN_TOKEN" in error_names(info.value)


def test_admin_token_value_is_never_echoed_on_other_errors():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(CORS_ORIGINS="*"))
    message = error_names(info.value)
    assert "CORS_ORIGINS" in message
    assert BASE_ENV["ADMIN_TOKEN"] not in message


DEMO_ENV = {
    "APP_ENV": "demo",
    "DATABASE_URL": "postgresql://huice:pw@10.0.0.5:5432/huice",
    "DEMO_ACCESS_MODE": "restricted",
    "DEMO_SESSION_SECRET": "demo-session-secret-0123456789abcdef",  # 36 位，与 ADMIN_TOKEN 不同
}


def test_restricted_mode_requires_demo_session_secret():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(**{k: v for k, v in DEMO_ENV.items() if k != "DEMO_SESSION_SECRET"}))
    message = error_names(info.value)
    assert "DEMO_SESSION_SECRET" in message
    assert DEMO_ENV["DEMO_SESSION_SECRET"] not in message


def test_short_demo_session_secret_is_rejected():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(**{**DEMO_ENV, "DEMO_SESSION_SECRET": "too-short-secret"}))
    assert "DEMO_SESSION_SECRET" in error_names(info.value)


def test_demo_session_secret_must_differ_from_admin_token():
    """两个机密取同一个值时，两层门禁会退化成一把钥匙，必须拒绝（M2 复审）。"""
    same = BASE_ENV["ADMIN_TOKEN"]
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(**{**DEMO_ENV, "DEMO_SESSION_SECRET": same}))

    message = error_names(info.value)
    assert "DEMO_SESSION_SECRET" in message
    assert same not in message  # 只报变量名，不回显任何值


def test_restricted_mode_accepts_a_separate_session_secret():
    settings = Settings.from_env(env(**DEMO_ENV))
    assert settings.demo_access_mode == "restricted"
    assert settings.demo_session_secret == DEMO_ENV["DEMO_SESSION_SECRET"]
    assert settings.demo_session_secret != settings.admin_token


def test_local_mode_does_not_require_demo_session_secret():
    settings = Settings.from_env(env())
    assert settings.demo_session_secret == ""


@pytest.mark.parametrize(
    "origin",
    ["*", "http://127.0.0.1:5173/path", "ftp://example.com", "example.com"],
)
def test_invalid_cors_origins_are_rejected(origin):
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(CORS_ORIGINS=origin))
    assert "CORS_ORIGINS" in error_names(info.value)


def test_non_loopback_host_is_rejected_in_local_mode():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(API_HOST="0.0.0.0"))
    assert "API_HOST" in error_names(info.value)


def test_deepseek_mode_requires_model_settings():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(MODEL_MODE="deepseek"))
    message = error_names(info.value)
    for name in ("DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "DEEPSEEK_API_KEY"):
        assert name in message


def test_deepseek_mode_reports_key_name_without_value():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(
            env(
                MODEL_MODE="deepseek",
                DEEPSEEK_BASE_URL="https://api.deepseek.com",
                DEEPSEEK_MODEL="deepseek-chat",
            )
        )
    message = error_names(info.value)
    assert "DEEPSEEK_API_KEY" in message
    assert "deepseek-chat" not in message
    assert "api.deepseek.com" not in message


def test_deepseek_mode_rejects_non_http_base_url():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(
            env(
                MODEL_MODE="deepseek",
                DEEPSEEK_BASE_URL="api.deepseek.com",
                DEEPSEEK_MODEL="deepseek-chat",
                DEEPSEEK_API_KEY="k-0123456789",
            )
        )
    assert "DEEPSEEK_BASE_URL" in error_names(info.value)


def test_maas_mode_is_no_longer_accepted():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(MODEL_MODE="maas"))
    assert "MODEL_MODE" in error_names(info.value)


def test_deepseek_mode_accepts_complete_settings():
    settings = Settings.from_env(
        env(
            MODEL_MODE="deepseek",
            DEEPSEEK_BASE_URL="https://api.deepseek.com",
            DEEPSEEK_MODEL="deepseek-chat",
            DEEPSEEK_API_KEY="k-0123456789",
        )
    )
    assert settings.model_mode == "deepseek"
    assert settings.deepseek_model == "deepseek-chat"


def test_obs_mode_requires_bucket_endpoint_and_credentials():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(OBJECT_STORE_MODE="obs"))
    message = error_names(info.value)
    for name in ("OBS_BUCKET", "OBS_ENDPOINT", "OBS_AK", "OBS_SK"):
        assert name in message


def test_obs_mode_reports_credential_names_without_values():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(
            env(OBJECT_STORE_MODE="obs", OBS_BUCKET="huice-policies", OBS_AK="AK-only")
        )
    message = error_names(info.value)
    assert "OBS_SK" in message
    assert "AK-only" not in message
    assert "huice-policies" not in message


def test_obs_mode_accepts_complete_settings():
    settings = Settings.from_env(
        env(
            OBJECT_STORE_MODE="obs",
            OBS_BUCKET="huice-policies",
            OBS_ENDPOINT="obs.cn-south-1.myhuaweicloud.com",
            OBS_AK="AK-test",
            OBS_SK="SK-test",
        )
    )
    assert settings.object_store_mode == "obs"
    assert settings.obs_endpoint == "obs.cn-south-1.myhuaweicloud.com"


def test_demo_env_requires_restricted_mode():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(APP_ENV="demo"))
    assert "DEMO_ACCESS_MODE" in error_names(info.value)


def test_local_env_rejects_restricted_mode():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(DEMO_ACCESS_MODE="restricted"))
    assert "DEMO_ACCESS_MODE" in error_names(info.value)


def test_database_url_must_be_postgres():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(DATABASE_URL="sqlite:///local.db"))
    assert "DATABASE_URL" in error_names(info.value)


def test_local_object_path_is_absolute():
    settings = Settings.from_env(env())
    assert settings.local_object_path.is_absolute()


def test_run_lifecycle_defaults_are_deploy_parameters():
    """E3 B2：上限与扫描间隔有默认值，但不写进业务口径——部署可覆盖。"""

    settings = Settings.from_env(env())
    assert settings.run_max_duration_seconds == 7200
    assert settings.run_lifecycle_start_retry_seconds == 60
    assert settings.run_lifecycle_start_recalibrate_seconds == 600
    assert settings.run_interrupt_scan_seconds == 3600

    overridden = Settings.from_env(
        env(RUN_MAX_DURATION_SECONDS="5400", RUN_INTERRUPT_SCAN_SECONDS="900")
    )
    assert overridden.run_max_duration_seconds == 5400
    assert overridden.run_interrupt_scan_seconds == 900


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_run_lifecycle_values_must_be_positive_integers(value):
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(RUN_MAX_DURATION_SECONDS=value))
    assert "RUN_MAX_DURATION_SECONDS" in error_names(info.value)


def test_lifecycle_contract_behaviour_is_off_by_default():
    """扫描与 API-12 409 是新契约行为：默认关闭，等与契约/前端类型同窗再打开。"""

    assert Settings.from_env(env()).run_lifecycle_contract_enabled is False
    assert (
        Settings.from_env(env(RUN_LIFECYCLE_CONTRACT_ENABLED="1")).run_lifecycle_contract_enabled
        is True
    )


def test_lifecycle_flag_only_accepts_true_or_false():
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(RUN_LIFECYCLE_CONTRACT_ENABLED="maybe"))
    assert "RUN_LIFECYCLE_CONTRACT_ENABLED" in error_names(info.value)


def test_ocr_must_be_all_or_nothing():
    """只配一半是最常见的配置事故：启动时就按名字报出来，别等到第一次上传图片。"""

    with pytest.raises(ConfigError) as info:
        Settings.from_env(env(OCR_ENDPOINT="ocr.cn-north-4.myhuaweicloud.com", OCR_AK="AK-only"))
    message = error_names(info.value)
    assert "OCR_ENDPOINT/OCR_PROJECT_ID/OCR_AK/OCR_SK" in message
    assert "AK-only" not in message


def test_ocr_settings_are_optional():
    settings = Settings.from_env(env())
    assert settings.ocr_endpoint == ""
    assert settings.ocr_ak == ""

    complete = Settings.from_env(
        env(
            OCR_ENDPOINT="ocr.cn-north-4.myhuaweicloud.com",
            OCR_PROJECT_ID="0123456789abcdef0123456789abcdef",
            OCR_AK="AK-test",
            OCR_SK="SK-test",
        )
    )
    assert complete.ocr_project_id == "0123456789abcdef0123456789abcdef"
