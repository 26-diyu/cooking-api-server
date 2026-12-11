import json
import os
import re
import urllib.request

from youtube_transcript_api import YouTubeTranscriptApi

from cooking_api_server.data_model import Transcript, TimestampText, RecipeContent
from cooking_api_server.youtube_client import YouTubeError, fetch_video_info
import cv2
import yt_dlp

VIDEO_URL_PATTERN = re.compile(
    r"(?:youtu\.be/|youtube(?:-nocookie)?\.com/(?:watch/?\?(?:[^\s#]*&)?v=|shorts/|live/|embed/|v/))"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)

def find_video_url(text):
    """Find a link to a video and return it in the form https://www.youtube.com/watch?v=<id>."""
    match = VIDEO_URL_PATTERN.search(text)
    return f"https://www.youtube.com/watch?v={match.group(1)}" if match else None

def find_latest_video_url(messages: list):
    """Find the most recent link in the stored messages of a conversation."""
    for message in reversed(messages):
        if message["mtype"] == "text":
            text = message["content"]["text"]
            if "youtu.be" in text.lower() or "youtube.com" in text.lower():
                # None if it is not a video, rather than silently using an older link
                return find_video_url(text)
    return None

def describe_missing_video(messages: list) -> list:
    """Explain why there is no video, unless the user simply has not sent a link yet."""
    text = messages[-1]["content"]["text"] if messages and messages[-1]["mtype"] == "text" else ""
    if re.search(r"https?://|www\.|youtu\.be|youtube\.com", text, re.IGNORECASE):
        return ["No valid YouTube URL found"]
    return []

def find_recipe(messages: list, video_url):
    """Find the latest recipe message for the video, or for any video if there is no link."""
    image_directory = f"data/{video_url.split('v=')[-1]}/" if video_url else ""
    for message in reversed(messages):
        if message["mtype"] == "recipe":
            steps = message["content"]["steps"]
            if steps and steps[0]["image_path"].startswith(image_directory):
                return message
    return None

class YouTubeUtil:
    def __init__(self):
        self.youtube_transcript_api = YouTubeTranscriptApi()

    def format_timestamp(self, ms):
        """Converts milliseconds to HH:MM:SS or MM:SS format."""
        seconds = int(ms // 1000)
        minutes, secs = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours > 0:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"

    def get_transcript(self, video_url, langs=["en-US", "en", "en-GB", "en-IN"]):
        ydl_opts = {
            'extractor_args': {
                'youtube': {
                    'player_client': ['ios', 'android'],
                }
            },
            'concurrent_fragment_downloads': 4,
            'outtmpl': '%(title)s.%(ext)s',
            "skip_download": True,  # Do not download video/audio bytes
            "writesubtitles": True,  # Extract manual subtitles
            "writeautomaticsub": True,  # Fallback to auto-generated captions
            "quiet": True,  # Suppress CLI logging output
        }

        info = fetch_video_info(video_url, ydl_opts)

        # Check manual subtitles first, fallback to automatic captions
        subtitles = info.get("subtitles") or info.get("automatic_captions")

        if not subtitles or len(set(langs).intersection(subtitles.keys())) == 0:
            available = list(subtitles.keys()) if subtitles else []
            print(f"Languages '{langs}' not found. Available: {available}")
            raise YouTubeError("Sorry, I couldn't find English captions for this video.")

        available_langs = list(set(langs).intersection(subtitles.keys()))
        # Find the json3 or vtt format track for parsing
        sub_formats = subtitles[available_langs[0]]
        track_url = None
        for fmt in sub_formats:
            if fmt.get("ext") == "json3":
                track_url = fmt.get("url")
                break

        # Fallback to first available URL format if json3 is absent
        if not track_url:
            track_url = sub_formats[0]["url"]

        # Fetch subtitle content directly via HTTP
        req = urllib.request.Request(track_url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError) as e:
            print("Failed to download the captions:", e)
            raise YouTubeError("Sorry, I couldn't get the captions of this video from YouTube.") from e

        # Parse text segments from YouTube json3 format
        transcript_data = []
        for event in data.get("events", []):
            start_ms = event.get("tStartMs", 0)
            if "segs" in event:
                text = "".join(seg.get("utf8", "") for seg in event["segs"]).strip()
                if text and text != "\n":
                    transcript_data.append({
                        "timestamp": self.format_timestamp(start_ms),
                        "start_ms": start_ms,
                        "text": text
                    })

        return transcript_data

    def fetch_transcript(self, video_url) -> Transcript:
        video_id = video_url.split("v=")[-1]
        #transcript_response = self.youtube_transcript_api.fetch(video_id=video_id, languages=["en-US", "en", "en-GB", "en-IN"])
        transcript_data = self.get_transcript(video_url)
        transcript = Transcript(video_id=video_id, language="en", timestamp_texts=[])
        for entry in transcript_data:
            start_time = int((entry["start_ms"]/1000.0)*100)/100.0
            text = entry["text"]
            transcript.timestamp_texts.append(TimestampText(timestamp=start_time, text=text))
        return transcript

    def load_transcript(self, relational_database, video_url) -> dict:
        """Return the stored transcript, fetching and storing it first if necessary."""
        video_id = video_url.split("v=")[-1]
        transcript = relational_database.get_transcript(video_id=video_id)
        if transcript is None:
            fetched = self.fetch_transcript(video_url)
            transcript_id = relational_database.insert_transcript(fetched)
            print("transcript id:", transcript_id)
            transcript = fetched.model_dump()
        print("transcript:", transcript)
        return transcript

    def download_key_frames(self, recipe_content: RecipeContent, video_url):
        video_id = video_url.split("v=")[-1]
        output_dir = f'data/{video_id}/key-frames'
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)
        ydl_opts = {
            'format': 'bestvideo[ext=mp4]/best[ext=mp4]/best',
            'quiet': True,
            'no_warnings': True
        }

        print("Fetching video stream URL...")
        print("video_url:", video_url)
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
            stream_url = info['url']
            video_title = info.get('description', 'video')
            print("video_description:", video_title)

        # Open the video stream with OpenCV
        cap = cv2.VideoCapture(stream_url, cv2.CAP_FFMPEG)

        if not cap.isOpened():
            print("Error: Could not open video stream.")
            return

        # Get video properties
        fps = cap.get(cv2.CAP_PROP_FPS)
        print(f"Connected to stream. Video FPS: {fps}")

        for key_step in recipe_content.steps:
            timestamp = key_step.timestamp
            filename = f"{output_dir}/frame_at_{timestamp}s.jpg"
            if os.path.exists(filename):
                print("File already exists. Skipping download.")
                continue
            # Calculate the frame number based on timestamp and FPS
            frame_number = int(timestamp * fps)

            # Set the video capture position to the specific frame
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_number)

            # Read the frame
            success, frame = cap.read()

            if success:
                cv2.imwrite(filename, frame)
                print(f"Successfully saved: {filename}")
            else:
                print(f"Failed to extract frame at {timestamp} seconds (Frame index: {frame_number}).")

        # Clean up
        cap.release()
        print("Finished extracting frames.")