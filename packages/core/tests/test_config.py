import pytest
from mtt_core.config import Settings
from pydantic import ValidationError


def test_local_defaults_remain_developer_friendly():
    settings = Settings(environment="local", _env_file=None)
    assert settings.cookie_secure is False
    assert settings.compute_backend == "cpu"
    assert settings.cpu_threads == 0
    assert settings.auth_disabled is False
    assert settings.jwt_expire_minutes == 24 * 60
    assert settings.compute_idle_seconds == 300
    assert settings.queue_backend == "redis"


def test_deployed_environment_rejects_development_secrets_and_plaintext():
    with pytest.raises(ValidationError, match="Configuración insegura"):
        Settings(environment="production", _env_file=None)


def test_deployed_environment_accepts_explicit_security_policy():
    settings = Settings(
        environment="production",
        database_url="postgresql+asyncpg://user:pass@db:5432/mtt?ssl=require",
        redis_url="rediss://redis:6379/0",
        jwt_secret="a-unique-production-secret-with-32-chars",
        cookie_secure=True,
        cors_origins=["https://app.example.test"],
        s3_endpoint="https://objects.example.test",
        s3_access_key="production-access",
        s3_secret_key="production-secret",
        s3_server_side_encryption="AES256",
        retention_derived_days=30,
        auth_disabled=False,
        google_client_id="web-client.apps.googleusercontent.com",
        _env_file=None,
    )
    assert settings.environment == "production"


def test_deployed_environment_rejects_disabled_authentication():
    with pytest.raises(ValidationError, match="MTT_AUTH_DISABLED"):
        Settings(
            environment="production",
            auth_disabled=True,
            database_url="postgresql+asyncpg://user:pass@db:5432/mtt?ssl=require",
            redis_url="rediss://redis:6379/0",
            jwt_secret="a-unique-production-secret-with-32-chars",
            cookie_secure=True,
            cors_origins=["https://app.example.test"],
            s3_endpoint="https://objects.example.test",
            s3_access_key="production-access",
            s3_secret_key="production-secret",
            s3_server_side_encryption="AES256",
            retention_derived_days=30,
            google_client_id="web-client.apps.googleusercontent.com",
            _env_file=None,
        )


def test_deployed_azure_profile_accepts_managed_identity_storage_and_elastic_gpu():
    settings = Settings(
        environment="production",
        database_url="postgresql+asyncpg://user:pass@db:5432/mtt?ssl=require",
        queue_backend="database",
        redis_url="redis://not-used-in-this-profile:6379/0",
        jwt_secret="a-unique-production-secret-with-32-chars",
        cookie_secure=True,
        cors_origins=["https://app.example.test"],
        storage_backend="azure_blob",
        azure_storage_account_url="https://music.blob.core.windows.net",
        azure_storage_container="mtt-artifacts",
        retention_derived_days=30,
        quality_profile_enabled=True,
        compute_backend="cuda",
        compute_control_backend="webhook",
        compute_control_url="https://controller.example.test/api/activate",
        compute_control_token="a-long-random-compute-control-token",
        google_client_id="web-client.apps.googleusercontent.com",
        _env_file=None,
    )
    assert settings.elastic_compute_enabled is True
    assert settings.compute_idle_seconds == 300
    assert settings.queue_backend == "database"


def test_deployed_serverless_gpu_does_not_require_activation_webhook():
    settings = Settings(
        environment="production",
        database_url="postgresql+asyncpg://user:pass@db:5432/mtt?ssl=require",
        queue_backend="database",
        jwt_secret="a-unique-production-secret-with-32-chars",
        cookie_secure=True,
        cors_origins=["https://app.example.test"],
        storage_backend="azure_blob",
        azure_storage_account_url="https://music.blob.core.windows.net",
        azure_storage_container="mtt-artifacts",
        retention_derived_days=30,
        quality_profile_enabled=True,
        compute_backend="cuda",
        compute_control_backend="serverless",
        compute_control_token="a-long-random-compute-control-token",
        google_client_id="web-client.apps.googleusercontent.com",
        _env_file=None,
    )

    assert settings.elastic_compute_enabled is True
    assert settings.compute_control_url is None
