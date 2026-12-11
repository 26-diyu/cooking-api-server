import pytest

from cooking_api_server.youtube_util import YouTubeUtil, find_latest_video_url, find_video_url


@pytest.mark.parametrize(
    ("ms", "expected"),
    [(0, "00:00"), (65_999, "01:05"), (3_661_000, "01:01:01")],
)
def test_format_timestamp(ms, expected):
    assert YouTubeUtil().format_timestamp(ms) == expected


def test_fetch_transcript(monkeypatch):
    util = YouTubeUtil()
    monkeypatch.setattr(util, "get_transcript", lambda url: [{"start_ms": 1239, "text": "Chop onions"}])

    transcript = util.fetch_transcript("https://www.youtube.com/watch?v=abc123")

    assert transcript.video_id == "abc123"
    assert transcript.timestamp_texts[0].timestamp == 1.23
    assert transcript.timestamp_texts[0].text == "Chop onions"


@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/watch?v=Ab_-5678901",
        "https://www.youtube.com/watch?v=Ab_-5678901&t=30s",
        "https://www.youtube.com/watch?app=desktop&list=PL123&v=Ab_-5678901",
        "https://m.youtube.com/watch?v=Ab_-5678901",
        "https://youtu.be/Ab_-5678901",
        "https://youtu.be/Ab_-5678901?si=xyz&t=30",
        "youtu.be/Ab_-5678901",
        "https://www.youtube.com/shorts/Ab_-5678901",
        "https://www.youtube.com/live/Ab_-5678901?feature=share",
        "https://www.youtube.com/embed/Ab_-5678901",
        "(https://youtu.be/Ab_-5678901).",
    ],
)
def test_links_are_normalized(link):
    assert find_video_url(f"ingredients of {link} please") == "https://www.youtube.com/watch?v=Ab_-5678901"


@pytest.mark.parametrize(
    "text",
    [
        "no link",
        "https://www.youtube.com/@some-channel",
        "https://www.youtube.com/playlist?list=PL12345678901",
        "https://www.youtube.com/watch?v=tooshort",
        "https://www.youtube.com/watch?v=../../../../etc",
        "https://example.com/watch?v=Ab_-5678901",
    ],
)
def test_other_text_is_not_a_video_link(text):
    assert find_video_url(text) is None


def test_invalid_link_does_not_fall_back_to_an_older_one():
    messages = [
        {"mtype": "text", "content": {"text": value}}
        for value in ("https://youtu.be/Ab_-5678901", "now https://www.youtube.com/@some-channel")
    ]
    assert find_latest_video_url(messages) is None
    assert find_latest_video_url(messages[:1]) == "https://www.youtube.com/watch?v=Ab_-5678901"
