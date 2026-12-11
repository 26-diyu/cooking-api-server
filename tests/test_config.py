import pytest
from pydantic import ValidationError

from cooking_api_server.config import Settings


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # ignore the developer's .env
    for name in ("database_host", "database_name", "user_name"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("password", "hunter2")
    monkeypatch.delenv("shared_path", raising=False)


def test_shared_path_is_read_from_env_file(tmp_path):
    shared = tmp_path / "my shared folder"
    shared.mkdir()
    (tmp_path / ".env").write_text(f"shared_path={shared.as_posix()}\n")
    assert Settings().shared_path == shared


@pytest.mark.parametrize("env_file", ["", "shared_path=\n", "shared_path=C:/does/not/exist\n"])
def test_invalid_shared_path_is_reported_without_leaking_the_password(tmp_path, env_file):
    (tmp_path / ".env").write_text(env_file)
    with pytest.raises(ValidationError, match="shared_path") as error:
        Settings()
    assert "hunter2" not in str(error.value)
