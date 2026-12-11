import pytest


def test_session_without_cookies(client):
    response = client.get("/api/session")
    assert response.status_code == 200
    assert response.json() == {"status": "success", "message": "Session does not exist"}


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({}, "Bad Request"),
        ({"username": "ab", "password": "secret1"}, "Invalid Username"),
        ({"username": "alice", "password": "short"}, "Invalid Password"),
    ],
)
def test_create_user_rejects_invalid_credentials(client, payload, detail):
    response = client.post("/api/create-user", json=payload)
    assert response.status_code == 400
    assert response.json()["detail"] == detail


def test_recipe_image(client, main_module, tmp_path, monkeypatch):
    image_directory = tmp_path / "data"
    image_directory.mkdir()
    (image_directory / "frame.jpg").write_bytes(b"jpg")
    (tmp_path / "outside.jpg").write_bytes(b"private")
    monkeypatch.setattr(main_module, "IMAGE_DIRECTORY", image_directory.resolve())

    found = client.get("/api/recipe-image/data/frame.jpg")
    assert found.status_code == 200
    assert found.content == b"jpg"
    assert client.get("/api/recipe-image/data/missing.jpg").status_code == 404
    assert client.get("/api/recipe-image/data/notes.txt").status_code == 400
    assert client.get("/api/recipe-image/data/..%2Foutside.jpg").status_code == 403
