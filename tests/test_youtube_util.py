import pytest

from cooking_api_server.youtube_util import YouTubeUtil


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
