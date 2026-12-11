import pytest

from cooking_api_server.data_model import TextContent, TextMessage

STREAM = "/api/generate-batch/stream-concurrent?recipe_conversation_id=1&message_id=abc"


@pytest.fixture
def session_cookies(user_client):
    response = user_client.post("/api/guest-session")
    cookies = dict(response.cookies)
    user_client.cookies.clear()
    return cookies


def cookie_header(**cookies):
    return {"Cookie": "; ".join(f"{name}={value}" for name, value in cookies.items())}


def test_stream_rejects_missing_or_made_up_sessions(user_client, session_cookies):
    username = session_cookies["username"]
    assert user_client.get(STREAM).status_code == 401
    assert user_client.get(STREAM, headers=cookie_header(username=username)).status_code == 401
    assert user_client.get(STREAM, headers=cookie_header(username=username, session_id="made-up")).status_code == 401
    # a valid session of somebody else
    other = cookie_header(username="alice", session_id=session_cookies["session_id"])
    assert user_client.get(STREAM, headers=other).status_code == 401


def test_stream_accepts_a_valid_session_until_logout(user_client, session_cookies):
    headers = cookie_header(**session_cookies)
    response = user_client.get(STREAM, headers=headers)
    assert response.status_code == 200
    assert "batch_complete" in response.text

    user_client.post("/api/delete-session", headers=headers)
    assert user_client.get(STREAM, headers=headers).status_code == 401


def test_session_ids_are_not_logged(user_client, session_cookies, main_module, monkeypatch, capfd):
    class Classifier:
        def classify(self, user_message, previous_message):
            return type("Result", (), {"intent": main_module.IntentEnum.UNKNOWN})()

    monkeypatch.setattr(main_module, "hybrid_intent_classifier", Classifier())
    headers = cookie_header(**session_cookies)
    message = TextMessage(frm="user", content=TextContent(text="hi")).model_dump()
    requests = [
        ("GET", "/api/session", None),
        ("GET", "/api/guest-session", None),
        ("POST", "/api/guest-session", None),
        ("POST", "/api/create-session", {"username": session_cookies["username"], "password": "x"}),
        ("GET", "/api/recipe-conversation/0", None),
        ("GET", "/api/recipe-conversation/1", None),
        ("POST", "/api/recipe-conversation/1", {"messages": [message]}),
        ("GET", "/api/recipe-conversation-list", None),
        ("GET", STREAM, None),
        ("POST", "/api/delete-session", None),
    ]
    for method, url, body in requests:
        assert user_client.request(method, url, json=body, headers=headers).status_code == 200, url
    output = "".join(capfd.readouterr())
    assert session_cookies["username"] in output
    assert session_cookies["session_id"] not in output
