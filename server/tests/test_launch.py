import launch


def test_init_only_preserves_partial_config_and_password(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text('JWT_SECRET=keep-secret\nDATA_DIR="dir with spaces"\n', encoding="utf-8")
    monkeypatch.setattr(launch, "ENV_PATH", path)
    for key in launch._REQUIRED:
        monkeypatch.delenv(key, raising=False)
    password = 'hello \\ " ${TEST} #'
    monkeypatch.setattr("sys.argv", [
        "launch.py", "--init-only", "--owner-username", "Владелец",
        "--owner-password", password,
    ])
    monkeypatch.setattr(launch, "_ask_debug", lambda: False)
    assert launch.main() == 0
    env = launch._parse_env(path)
    assert env["JWT_SECRET"] == "keep-secret"
    assert env["DATA_DIR"] == "dir with spaces"
    assert env["OWNER_PASSWORD"] == password
    assert launch._env_is_complete(env)


def test_init_only_uses_environment_without_creating_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(launch, "ENV_PATH", path)
    monkeypatch.setattr("sys.argv", ["launch.py", "--init-only"])
    assert launch.main() == 0
    assert not path.exists()
