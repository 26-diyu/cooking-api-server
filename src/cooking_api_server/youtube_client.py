import time

import yt_dlp

MAX_ATTEMPTS = 4
RETRY_DELAY_SECONDS = 1


class YouTubeError(Exception):
    """YouTube could not provide what was asked for. The message is safe to show to users."""


def _with_retries(operation):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return operation()
        except yt_dlp.utils.DownloadError as e:
            print(f"YouTube request failed (attempt {attempt}/{MAX_ATTEMPTS}):", e)
            if attempt == MAX_ATTEMPTS:
                raise YouTubeError("Sorry, I couldn't get this video from YouTube.") from e
            time.sleep(RETRY_DELAY_SECONDS * attempt)


def fetch_video_info(video_url, ydl_opts) -> dict:
    """Fetch metadata (description, subtitles) without downloading the video."""
    # YouTube intermittently offers no video formats. yt-dlp treats that as an error
    # by default, although the metadata itself is present.
    ydl_opts = {**ydl_opts, 'ignore_no_formats_error': True}

    def fetch():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(video_url, download=False)

    return _with_retries(fetch)


def download_video(video_url, ydl_opts) -> None:
    def download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([video_url])

    _with_retries(download)
