import asyncio
import json
import os
import uuid
import random
import time
from typing import Annotated
from pydantic import BaseModel

from fastapi import FastAPI, Response, HTTPException, status, Cookie
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse
import yt_dlp
import cv2

from cooking_api_server.data_model import Messages, RecipeConversationList, TextMessage, TextContent
from cooking_api_server.generic_response_generator import GenericResponseGenerator
from cooking_api_server.ingredient_extractor import IngredientExtractor
from cooking_api_server.intent_classifier import HybridIntentClassifier, IntentEnum
from cooking_api_server.relational_database import RelationalDatabase, RecipeConversation
from cooking_api_server.user_session import UserSession
from cooking_api_server.recipe_generator import RecipeGenerator
from cooking_api_server.recipe_improver import RecipeImprover
from cooking_api_server.youtube_client import YouTubeError, download_video

app = FastAPI(title="Cooking Recipe API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "https://localhost:5173"], # Your frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
relational_database = RelationalDatabase.get_instance()
hybrid_intent_classifier = HybridIntentClassifier()

BASE_PATH = "C:/Users/Gautam Solanki/Desktop/projects/cooking-shared"
IMAGE_DIRECTORY = Path(BASE_PATH + "/data").resolve()

class Cookies(BaseModel):
    username: str | None = None
    session_id: str | None = None

class UserCredentials(BaseModel):
    username: str | None = None
    password: str | None = None

class SessionResponse(BaseModel):
    status: str
    message: str

class GuestSessionResponse(BaseModel):
    status: str
    message: str

class CreateUserResponse(BaseModel):
    status: str
    message: str

@app.post("/api/create-user", response_model=CreateUserResponse)
def create_user(request_payload: UserCredentials) -> CreateUserResponse:
    if request_payload is None or request_payload.username is None or request_payload.password is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bad Request")
    if len(request_payload.username) < 3:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Username")
    if len(request_payload.password) < 6:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Password")
    try:
        if relational_database.insert_user(request_payload.username, request_payload.password):
            return CreateUserResponse(status="success", message="User created successfully")
        else:
            return CreateUserResponse(status="failure", message="Username already exists")
    except Exception as e:
        print("Exception while inserting user: ", e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

@app.get("/api/session", response_model=SessionResponse)
def get_guest_session(cookies: Annotated[Cookies, Cookie()]) -> SessionResponse:
    print("cookies:", cookies)
    if (cookies is not None
            and cookies.session_id is not None
            and cookies.session_id != ""
            and cookies.username is not None
            and cookies.username != ""):
        return SessionResponse(
            status = "success",
            message="Session already exists")
    return SessionResponse(
        status="success",
        message="Session does not exist")

@app.post("/api/delete-session", response_model=SessionResponse)
def delete_session(response: Response, cookies: Annotated[Cookies, Cookie()]) -> SessionResponse:
    user_session = UserSession()
    print("cookies:", cookies)
    if (cookies is None
            or cookies.session_id is None
            or cookies.session_id == ""
            or cookies.username is None
            or cookies.username == "" or not user_session.is_valid(cookies.username, cookies.session_id)):
        return SessionResponse(
            status = "success",
            message="No valid session exists")
    try:
        if relational_database.update_session(cookies.username, cookies.session_id, active=False):
            response.delete_cookie(key="session_id")
            response.delete_cookie(key="username")
            return SessionResponse(
                status="success",
                message="Session deleted successfully")
        else:
            return SessionResponse(status="failure", message="Failed to delete session")
    except Exception as e:
        print("Exception while deleting session: ", e)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

@app.post("/api/create-session", response_model=SessionResponse)
def create_session(response: Response, request_payload: UserCredentials, cookies: Annotated[Cookies, Cookie()]) -> SessionResponse:
    user_session = UserSession()
    print("cookies:", cookies)
    if (cookies is not None
            and cookies.session_id is not None
            and cookies.session_id != ""
            and cookies.username is not None
            and cookies.username != "" and user_session.is_valid(request_payload.username, cookies.session_id)):
        return SessionResponse(
            status = "success",
            message="Session already exists")

    if not user_session.authenticate(request_payload.username, request_payload.password):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    session_id = str(uuid.uuid4())
    response.set_cookie(
        key="session_id",
        value=session_id,
        httponly=True,  # Prevents JavaScript client-side access (XSS defense)
        samesite="none",  # CSRF defense
        max_age=86400,  # Cookie expiration in seconds
        secure=True
    )

    response.set_cookie(
        key="username",
        value=request_payload.username,
        httponly=True,
        samesite="none",
        max_age=86400,
        secure=True
    )

    if user_session.create(request_payload.username, session_id, expiry=86400):
        return SessionResponse(
            status = "success",
            message="Session created successfully"
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error while creating guest session"
        )


@app.post("/api/guest-session", response_model=GuestSessionResponse)
def create_guest_session(response: Response, cookies: Annotated[Cookies, Cookie()]) -> GuestSessionResponse:
    user_session = UserSession()
    print("cookies:", cookies)
    if (cookies is not None
            and cookies.session_id is not None
            and cookies.session_id != ""
            and cookies.username is not None
            and cookies.username != "" and user_session.is_valid(cookies.username, cookies.session_id)):
        return GuestSessionResponse(
            status = "success",
            message="Guest session already exists")
    session_id = str(uuid.uuid4())
    username = f"guest{session_id[:8]}"
    #username = "guest123458"
    response.set_cookie(
        key="session_id",
        value=session_id,
        httponly=True,  # Prevents JavaScript client-side access (XSS defense)
        samesite="none",  # CSRF defense
        max_age=86400,  # Cookie expiration in seconds
        secure=True
    )

    response.set_cookie(
        key="username",
        value=username,
        httponly=True,
        samesite="none",
        max_age=86400,
        secure=True
    )

    if user_session.create(username, session_id, expiry=86400):
        return GuestSessionResponse(
            status = "success",
            message="Guest session created successfully"
        )
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error while creating guest session"
        )

@app.get("/api/guest-session", response_model=GuestSessionResponse)
def get_guest_session(cookies: Annotated[Cookies, Cookie()]) -> GuestSessionResponse:
    print("cookies:", cookies)
    if (cookies is not None
            and cookies.session_id is not None
            and cookies.session_id != ""
            and cookies.username is not None
            and cookies.username != ""):
        return GuestSessionResponse(
            status = "success",
            message="Guest session already exists")
    return GuestSessionResponse(
        status="success",
        message="Guest session does not exist")

@app.get("/api/recipe-conversation-list", response_model=RecipeConversationList)
def get_recipe_conversation_list(cookies: Annotated[Cookies, Cookie()]) -> RecipeConversationList:
    user_session = UserSession()
    print("cookies:", cookies)
    print("cookies:", cookies)
    print("cookies.session_id:", cookies.session_id)
    print("cookies.username:", cookies.username)
    if cookies is None or not user_session.is_valid(cookies.username, cookies.session_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session cookies missing or expired"
        )
    recipe_conversation_list = relational_database.get_recipe_conversation_list(cookies.username)
    recipe_conversation_list_response = RecipeConversationList(username=cookies.username, recipe_conversations=recipe_conversation_list)
    return recipe_conversation_list_response

@app.get("/api/recipe-conversation/{recipe_conversation_id}", response_model=RecipeConversation)
def get_recipe_conversation(recipe_conversation_id: int, cookies: Annotated[Cookies, Cookie()]) -> RecipeConversation:
    user_session = UserSession()
    print("cookies:", cookies)
    print("cookies.session_id:", cookies.session_id)
    print("cookies.username:", cookies.username)
    if cookies is None or not user_session.is_valid(cookies.username, cookies.session_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session cookies missing or expired"
        )
    if recipe_conversation_id == 0:
        response_payload = []
        initial_message = TextMessage(frm="ai",
                                      content=TextContent(text="Hi! Send me a YouTube cooking video link or click a recipe to get started."))
        response_payload.append(initial_message)
        recipe_conversation_id = relational_database.insert_recipe_conversation(cookies.username, response_payload)
        recipe_conversation = RecipeConversation(username=cookies.username,
                                                 id=recipe_conversation_id,
                                                 messages=response_payload)
    else:
        response_payload = relational_database.get_recipe_conversation_messages(username=cookies.username,
                                                                                recipe_conversation_id=recipe_conversation_id)
        recipe_conversation = RecipeConversation(username=cookies.username,
                                                 id=recipe_conversation_id,
                                                 messages=response_payload)
    return recipe_conversation

@app.post("/api/recipe-conversation/{recipe_conversation_id}", response_model=RecipeConversation)
def update_recipe_conversation(recipe_conversation_id: int, request_payload: Messages, cookies: Annotated[Cookies, Cookie()]) -> RecipeConversation:
    user_session = UserSession()
    print("cookies:", cookies)
    print("cookies.session_id:", cookies.session_id)
    print("cookies.username:", cookies.username)
    if cookies is None or not user_session.is_valid(cookies.username, cookies.session_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session cookies missing or expired"
        )
    messages = request_payload.messages
    print("messages:", messages)
    print("adding messages to the recipe conversation ...")
    recipe_conversation_id = relational_database.add_recipe_conversation(cookies.username, recipe_conversation_id, messages)
    print("added messages to the recipe conversation id:", recipe_conversation_id)
    recipe_conversation_messages = relational_database.get_recipe_conversation_messages(username=cookies.username, recipe_conversation_id=recipe_conversation_id)
    print("recipe_conversation_messages:", recipe_conversation_messages)
    last_text_messages = ""
    count = 0
    start = len(recipe_conversation_messages) - 1
    for i in range(start, -1, -1):
        message = recipe_conversation_messages[i]
        if message["mtype"] != "text":
            break
        last_text_messages = message["content"]["text"] + " " + last_text_messages
        count += 1
        if count >= 2:
            break

    print("last_text_messages:", last_text_messages)
    result = hybrid_intent_classifier.classify(last_text_messages)
    print("intent classification result:", result)
    if result.intent == IntentEnum.GENERATE_RECIPE:
        recipe_generator = RecipeGenerator(base_path=BASE_PATH)
        recipe_conversation = recipe_generator.generate_recipe(cookies.username, recipe_conversation_id, messages)
    elif result.intent == IntentEnum.IMPROVE_RECIPE:
        recipe_improver = RecipeImprover()
        recipe_conversation = recipe_improver.improve_recipe(cookies.username, recipe_conversation_id, recipe_conversation_messages)
    elif result.intent == IntentEnum.EXTRACT_INGREDIENTS:
        ingredient_extractor = IngredientExtractor()
        recipe_conversation = ingredient_extractor.extract_ingredients(cookies.username, recipe_conversation_id, recipe_conversation_messages)
    else:
        generic_response_generator = GenericResponseGenerator()
        recipe_conversation = generic_response_generator.generate_response(cookies.username, recipe_conversation_id, messages)
    return recipe_conversation

@app.get("/api/recipe-image/data/{filepath:path}", response_class=FileResponse)
async def get_jpg_image(filepath: str):
    """
    Delivers a JPG image from nested subdirectories safely.
    Example path: /images/subfolder/nature/photo.jpg
    """
    # Combine the base folder with the requested relative path and resolve it
    file_path = (IMAGE_DIRECTORY / filepath).resolve()

    # 1. Directory Traversal Protection
    # Verifies the resolved path is strictly inside IMAGE_DIRECTORY
    if not file_path.is_relative_to(IMAGE_DIRECTORY):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied.",
        )

    # 2. Extension Check
    if file_path.suffix.lower() not in [".jpg", ".jpeg"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. Only JPG/JPEG images are supported.",
        )

    # 3. File Existence Check
    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found.",
        )

    return FileResponse(
        path=file_path,
        media_type="image/jpeg",
        filename=file_path.name,
    )

# Maximum allowed concurrent image generations per request (or app-wide)
MAX_CONCURRENCY = 1
MAX_RETRIES = 5
# Global limit across the entire FastAPI app
GLOBAL_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENCY)

def extract_frame_at_timestamp(youtube_url: str, target_seconds: float, output_image_path):
    path_obj = Path(output_image_path)

    # Extract components
    output_dir = path_obj.parent
    output_file_name = path_obj.name

    print("output_dir:", output_dir)
    print("output_file_name:", output_file_name)

    # Define a small 2-second clip range around the target time to capture keyframes
    start_time = max(0, target_seconds - 1)
    end_time = target_seconds + 1

    # Time string format for yt-dlp: "*HH:MM:SS-HH:MM:SS" or "*SS-SS"
    section_str = f"*{start_time:.2f}-{end_time:.2f}"
    temp_clip_path = f"{output_dir}/temp_clip_{target_seconds}.mp4"

    # Configure yt-dlp to cut only the requested clip section via FFmpeg
    ydl_opts = {
        # 1. Switch InnerTube player clients to bypass web bot checks (iOS / Android)
        'extractor_args': {
            'youtube': {
                'player_client': ['ios', 'android'],
            }
        },

        # 2. Enable multi-fragment downloading to bypass single-stream speed limits
        'concurrent_fragment_downloads': 4,

        'outtmpl': '%(title)s.%(ext)s',

        'format': 'bestvideo[ext=mp4]/best[ext=mp4]',  # Single MP4 container for fast seeking
        'download_ranges': yt_dlp.utils.download_range_func(None, [(start_time, end_time)]),
        'force_keyframes_at_cuts': True,
        'outtmpl': temp_clip_path,
        'overwrites': True,
        'quiet': True,
    }

    print(f"Downloading slice around {target_seconds}s...")
    try:
        download_video(youtube_url, ydl_opts)
    except YouTubeError:
        print(f"Giving up on the frame at {target_seconds}s.")
        return False

    # Open the downloaded clip locally in OpenCV
    cap = cv2.VideoCapture(temp_clip_path)
    if not cap.isOpened():
        print("Failed to open downloaded video clip.")
        return False

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    # Calculate offset frame inside the 2-second clip
    relative_target = target_seconds - start_time
    target_frame_idx = int(relative_target * fps)

    # Seek to the target frame index inside the local clip
    cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
    success, frame = cap.read()

    if success:
        cv2.imwrite(output_image_path, frame)
        print(f"Frame extracted successfully and saved to {output_image_path}")
    else:
        print("Failed to decode frame at calculated index.")

    cap.release()

    # Clean up the temporary file
    if os.path.exists(temp_clip_path):
        os.remove(temp_clip_path)

    return success

def _extract_frame_sync(timestamp: float, image_path: str) -> bool:
    """
    Synchronous blocking function containing yt_dlp and OpenCV code.
    Runs inside a thread pool to avoid blocking the asyncio event loop.
    """
    video_id = image_path.split("/")[1]
    output_dir = f'{BASE_PATH}/data/{video_id}/key-frames'
    filename = f"{output_dir}/frame_at_{timestamp}s.jpg"
    import os
    if os.path.exists(filename):
        print("File already exists. Skipping extraction:", filename)
        return True

    print("File does not exist. Downloading...", filename)
    ydl_opts = {
        'format': 'bestvideo[ext=mp4]/best[ext=mp4]/best',
        'quiet': True,
        'no_warnings': True
    }
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    for retry in range(1, MAX_RETRIES+1):
        print("retry:", retry)
        print("Opening video stream for video_url:", video_url)
        stream_url = None
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
            stream_url = info.get('url')

        if stream_url is None:
            print("Failed to open video stream.")
            continue
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp|timeout;5000000"
        cap = cv2.VideoCapture(stream_url, cv2.CAP_FFMPEG)
        if cap.isOpened():
            print("Successfully opened video stream!")
            fps = cap.get(cv2.CAP_PROP_FPS)
            print(f"Connected to stream. Video FPS: {fps}")
            print(f"timestamp {timestamp}")
            frame_number = int(timestamp * fps)
            print(f"Frame number: {frame_number}")
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            print(f"Total frames: {total_frames}")

            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_number)
            success, frame = cap.read()
            if success:
                cv2.imwrite(filename, frame)
                print(f"Successfully saved: {filename}")
                cap.release()
                return True
            else:
                print(f"Failed to save frame_number {frame_number} for file {filename}.")
        # Always release failed objects before retrying to free memory/sockets
        if cap is not None:
            cap.release()
        # Synchronous sleep inside thread
        time.sleep(random.uniform(0.3, 1.0))

    print(f"Failed to extract frame at {timestamp} seconds.")
    return False

async def generate_single_image(
        video_url: str,
        timestamp: float,
        image_path: str,
        queue: asyncio.Queue,
        semaphore: asyncio.Semaphore
):
    """
    Worker task wrapped with a Semaphore to control concurrency.
    """
    async with semaphore:
        print("Started task generate_single_image for timestamp ", timestamp)
        # 1. Start extraction update
        await queue.put({
            "event": "image_update",
            "data": json.dumps({
                "timestamp": timestamp,
                "image_path": image_path,
                "image_status": "extracting"
            })
        })
        await asyncio.sleep(random.uniform(0.3, 1.0))
        # 2. Run the blocking yt-dlp & cv2 extraction in a background thread
        # This keeps the asyncio event loop unblocked!
        success = await asyncio.to_thread(extract_frame_at_timestamp, video_url, timestamp, f"{BASE_PATH}/{image_path}")
        if success:
            status = relational_database.update_image_status(image_path, "extracted")
            if status:
                print("Successfully updated image status.")
            else:
                print("Failed to update image status.")
        payload = {
            "timestamp": timestamp,
            "image_path": image_path,
            "image_status": "extracted" if success else "extracting"
        }
        await queue.put({
            "event": "image_update",
            "data": json.dumps(payload)
        })

@app.get("/api/generate-batch/stream-concurrent")
async def stream_batch(recipe_conversation_id: int, message_id: str, cookies: Annotated[Cookies, Cookie()]):
    print("cookies:", cookies)
    print("cookies.session_id:", cookies.session_id)
    print("cookies.username:", cookies.username)
    #TO-DO validate the session
    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()

        # Limit active parallel runs to 10
        # semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

        timestamp_image_paths = relational_database.get_timestamp_image_paths(cookies.username, recipe_conversation_id, message_id)
        if timestamp_image_paths and len(timestamp_image_paths) > 0:
            (_timestamp, image_path) = timestamp_image_paths[0]
            video_id = image_path.split("/")[1]
            output_dir = f'{BASE_PATH}/data/{video_id}/key-frames'
            if not os.path.exists(output_dir):
                os.makedirs(output_dir, exist_ok=True)
            video_url = f"https://www.youtube.com/watch?v={video_id}"
            print("video_url:", video_url)
            # 1. Spawn all background tasks with the shared semaphore
            tasks = [
                asyncio.create_task(generate_single_image(video_url, timestamp, image_path, queue, GLOBAL_SEMAPHORE))
                for (timestamp, image_path) in timestamp_image_paths
            ]
        else:
            tasks = []

        # 2. Drain queue while tasks execute
        pending_tasks = set(tasks)

        while pending_tasks:
            while not queue.empty():
                event = await queue.get()
                yield event
                queue.task_done()

            # Clean finished tasks
            done_tasks = {t for t in pending_tasks if t.done()}
            pending_tasks -= done_tasks

            if pending_tasks and queue.empty():
                await asyncio.sleep(0.05)

        # 3. Final queue flush
        while not queue.empty():
            event = await queue.get()
            yield event
            queue.task_done()
        print("Completed a batch for extracting images.")
        # Batch completion event
        yield {
            "event": "batch_complete",
            "data": json.dumps({"status": "done"})
        }

    return EventSourceResponse(event_generator())
