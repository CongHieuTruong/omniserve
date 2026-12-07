from app.config import Settings


def test_upstream_timeout_accepts_new_and_legacy_environment_names(monkeypatch) -> None:
    monkeypatch.setenv("UPSTREAM_TIMEOUT", "42")
    assert Settings(_env_file=None).upstream_timeout == 42

    monkeypatch.delenv("UPSTREAM_TIMEOUT")
    monkeypatch.setenv("REQUEST_TIMEOUT_SECONDS", "17")
    assert Settings(_env_file=None).upstream_timeout == 17
