"""Guard against silently sending the wrong credential to a model provider."""

from app.config import TOKEN_HARBOR_MODEL, TOKEN_HARBOR_URL, Settings


def test_gateway_selection_and_key_isolation(tmp_path, monkeypatch):
    for name in (
        "TOKENHARBOUR_API",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
        "JOBS_PROVIDER",
        "LLM_PROVIDER",
        "LLM_MODEL",
        "LLM_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    file = tmp_path / ".env"
    file.write_text("TOKENHARBOUR_API=fixture-only\n")
    settings = Settings(_env_file=file, llm_base_url="https://example.org/v1")
    assert settings.llm_provider == "tokenharbor"
    assert settings.model_endpoint == TOKEN_HARBOR_URL
    assert settings.llm_model == TOKEN_HARBOR_MODEL
    assert settings.model_key.get_secret_value() == "fixture-only"
    assert settings.configured and settings.jobs_provider == "greenhouse"
    assert Settings(_env_file=file, jobs_provider="public").missing_credentials == []
    assert Settings(_env_file=file, jobs_provider="adzuna").missing_credentials == [
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
    ]
    assert "fixture-only" not in repr(settings)
    other = Settings(
        _env_file=file, llm_provider="compatible", llm_base_url="https://example.org/v1"
    )
    assert other.model_key is None
    assert "LLM_API_KEY" in other.missing_credentials

    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(
            _env_file=file,
            environment="production",
            auth_mode="guest",
            database_url="postgresql://u:p@localhost:5432/db",
            cors_origins=["https://app.example.com/"],
        )
