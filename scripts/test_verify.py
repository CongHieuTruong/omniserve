import sys
from types import SimpleNamespace

from scripts import verify
from scripts.verify import _is_sensitive_path, _sensitive_targets


def test_hook_commands_route_output_away_from_stdout(monkeypatch, capsys) -> None:
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(verify.subprocess, "run", fake_run)

    assert verify._run([sys.executable, "-c", "print('check')"], hook_output=True)

    output = capsys.readouterr()
    assert output.out == ""
    assert "check" in output.err
    assert captured["stdout"] is sys.stderr
    assert captured["stderr"] is sys.stderr


def test_full_verification_skips_missing_locust_and_runs_other_checks(
    monkeypatch, capsys
) -> None:
    commands = []
    monkeypatch.setattr(verify, "_check_repository_patterns", lambda quiet=False: True)
    monkeypatch.setattr(verify.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(
        verify,
        "_run",
        lambda command, env=None, hook_output=False: commands.append(command) or True,
    )

    assert verify._run_verification(quick=False)

    output = capsys.readouterr()
    assert "Skipping Locust import smoke" in output.out
    assert all("locustfile.py" not in " ".join(command) for command in commands)
    assert any("--no-incremental" in command for command in commands)
    assert any("pytest" in " ".join(command) for command in commands)
    assert any("plot_results.py" in " ".join(command) for command in commands)


def test_sensitive_path_guard_excludes_the_shared_env_example() -> None:
    assert _is_sensitive_path(".env")
    assert _is_sensitive_path("config/.env.local")
    assert _is_sensitive_path(".agents/mcp_config.json")
    assert _is_sensitive_path("k8s/secrets.yaml")
    assert not _is_sensitive_path(".env.example")
    assert not _is_sensitive_path("gateway/app/config.py")


def test_guard_detects_sensitive_patch_targets_and_shell_references() -> None:
    patch_args = {
        "patch": "*** Begin Patch\n*** Update File: .env.local\n+TOKEN=...\n"
    }
    command_args = {"command": "cat k8s/secrets.yaml"}

    assert _sensitive_targets(patch_args) == [".env.local"]
    assert _sensitive_targets(command_args) == ["k8s/secrets.yaml"]
