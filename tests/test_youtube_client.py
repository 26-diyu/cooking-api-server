import pytest
import yt_dlp

from cooking_api_server import youtube_client
from cooking_api_server.youtube_client import YouTubeError, download_video, fetch_video_info


@pytest.fixture
def fake_youtube(monkeypatch):
    """Replace yt-dlp with a fake that fails `failures` times before succeeding."""

    class FakeYouTube:
        failures = 0
        calls = 0
        options = None

        def __call__(self, options):
            self.options = options
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def _request(self):
            self.calls += 1
            if self.calls <= self.failures:
                raise yt_dlp.utils.DownloadError("Requested format is not available")

        def extract_info(self, url, download):
            self._request()
            return {"description": "Samosa"}

        def download(self, urls):
            self._request()

    fake = FakeYouTube()
    monkeypatch.setattr(youtube_client.yt_dlp, "YoutubeDL", fake)
    monkeypatch.setattr(youtube_client.time, "sleep", lambda seconds: None)
    return fake


def test_metadata_does_not_require_video_formats(fake_youtube):
    assert fetch_video_info("url", {"quiet": True}) == {"description": "Samosa"}
    assert fake_youtube.options == {"quiet": True, "ignore_no_formats_error": True}


def test_temporary_failures_are_retried(fake_youtube):
    fake_youtube.failures = 2
    download_video("url", {})
    assert fake_youtube.calls == 3


def test_gives_up_after_max_attempts(fake_youtube):
    fake_youtube.failures = 100
    with pytest.raises(YouTubeError):
        fetch_video_info("url", {})
    assert fake_youtube.calls == youtube_client.MAX_ATTEMPTS
