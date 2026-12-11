import threading
import time
from typing import Optional
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, Session, create_engine, select, Column, JSON
from urllib.parse import quote_plus

from cooking_api_server.config import Settings
from cooking_api_server.data_model import Messages, Transcript, TextMessage, TextContent, MessageItem, RecipeContent, RecipeStepImage
from cooking_api_server.passwords import hash_password, verify_password


DEFAULT_TITLE = "Recipe Conversation"

class Users(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True)
    password: str  # hashed, see passwords.py

class UserSession(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str
    session_id: str
    created_at: float = Field(default_factory=lambda: time.time())
    expiry: int = Field(default=86400)
    active: bool = Field(default=True)

class VideoTranscript(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    transcript: Optional[Transcript] = Field(default=None, sa_column=Column(JSON))

class RecipeConversation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: Optional[str] = Field(default=DEFAULT_TITLE)
    username: Optional[str] = Field(default="")
    messages: Optional[list[MessageItem]] = Field(default=None, sa_type=JSON)

def create_database_engine(echo=True):
    settings = Settings()
    encoded_password = quote_plus(settings.password)
    database_url = f"postgresql+psycopg://{settings.user_name}:{encoded_password}@localhost:5432/{settings.database_name}"
    # hide_parameters keeps password hashes and session ids out of the SQL log
    return create_engine(database_url, echo=echo, hide_parameters=True)

def usernames_are_unique(bind) -> bool:
    inspector = inspect(bind)
    unique = inspector.get_unique_constraints("users") + [i for i in inspector.get_indexes("users") if i["unique"]]
    return any(u["column_names"] == ["username"] for u in unique)

class RelationalDatabase:
    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = RelationalDatabase()
        return cls._instance

    def __init__(self):
        self.engine = create_database_engine()
        SQLModel.metadata.create_all(self.engine)
        if not usernames_are_unique(self.engine):
            # create_all does not alter existing tables
            raise RuntimeError("The users table must be migrated once. "
                               "Run: python -m cooking_api_server.migrate_users")

    def check_password(self, username, password) -> bool:
        with Session(self.engine) as session:
            user = session.exec(select(Users).where(Users.username == username)).first()
            return user is not None and verify_password(password, user.password)

    def insert_user(self, username, password):
        user = Users(username=username, password=hash_password(password))
        with Session(self.engine) as session:
            session.add(user)
            try:
                session.commit()
            except IntegrityError:
                print("Username already exists:", username)
                return False
            # Refresh to populate auto-generated fields like `id` from Postgres
            session.refresh(user)
            print(f"Created a user with id: {user.id}")
            if user.id is None or user.id <= 0:
                return False
            else:
                return True

    def update_session(self, username, session_id, active=False):
        with Session(self.engine) as session:
            statement = select(UserSession).where(
                UserSession.username == username,
                UserSession.session_id == session_id,
            )
            user_session = session.exec(statement).first()
            if user_session:
                user_session.active = False
                session.add(user_session)
                session.commit()
                session.refresh(user_session)
                print(f"\nUpdated {user_session.id}'s active flag to {user_session.active}")
                return True
        return False

    def create_user_session(self, username, session_id, expiry=86400):
        user_session = UserSession(username=username, session_id=session_id, expiry=expiry)
        try:
            with Session(self.engine) as session:
                session.add(user_session)
                session.commit()
                # Refresh to populate auto-generated fields like `id` from Postgres
                session.refresh(user_session)
                print(f"Created Session ID: {user_session.id}")
                return user_session.id
        except Exception as e:
            print("Failed to create user session:", e)
            return None

    def get_user_session(self, username, session_id):
        with Session(self.engine) as session:
            statement = select(UserSession).where(UserSession.username == username,
                                                  UserSession.session_id == session_id, UserSession.active == True)
            results = session.exec(statement).all()
            print("\n--- User Sessions ---")
            for us in results:
                print(f"{us.id}: {us.username}")
                return us.created_at, us.expiry
        return None, None

    def insert_transcript(self, transcript):
        transcript_sqlmodel = VideoTranscript(transcript=transcript.model_dump())
        try:
            with Session(self.engine) as session:
                session.add(transcript_sqlmodel)
                session.commit()
                # Refresh to populate auto-generated fields like `id` from Postgres
                session.refresh(transcript_sqlmodel)
                print(f"Created Transcript ID: {transcript_sqlmodel.id}")
                return transcript_sqlmodel.id
        except Exception as e:
            print("Failed to insert transcript:", e)
            return -1

    def get_transcript(self, video_id):
        with Session(self.engine) as session:
            statement = select(VideoTranscript).where(VideoTranscript.transcript["video_id"].as_string() == video_id)
            results = session.exec(statement).all()
            for transcript in results:
                print(f"{transcript.id}: {transcript.transcript}")
                return transcript.transcript
        return None

    def insert_recipe_conversation(self, username, messages):
        messages_dict_list = [msg.model_dump() for msg in messages]
        recipe_conversation = RecipeConversation(username=username, messages=messages_dict_list)
        try:
            with Session(self.engine) as session:
                session.add(recipe_conversation)
                session.commit()
                # Refresh to populate auto-generated fields like `id` from Postgres
                session.refresh(recipe_conversation)
                print(f"Created Recipe Conversation ID: {recipe_conversation.id}")
                return recipe_conversation.id
        except Exception as e:
            print("Failed to insert recipe conversation:", e)
            return -1

    def get_image_path_status(self, image_paths:list) -> dict:
        image_path_status = {}
        with Session(self.engine) as session:
            statement = select(RecipeStepImage).where(RecipeStepImage.image_path.in_(image_paths))
            results = session.exec(statement).all()
            for recipe_step_image in results:
                print(f"{recipe_step_image.image_path}: {recipe_step_image.image_status}")
                image_path_status[recipe_step_image.image_path] = recipe_step_image.image_status
        return image_path_status

    def get_recipe_conversation_messages(self, username:str, recipe_conversation_id:int):
        with Session(self.engine) as session:
            statement = select(RecipeConversation).where(
                                    RecipeConversation.username == username,
                                                RecipeConversation.id == recipe_conversation_id)
            results = session.exec(statement).all()
            for conversation in results:
                print(f"{conversation.id}: {conversation.messages}")
                for message in conversation.messages:
                    if message["mtype"] == "recipe":
                        print("Before updating message[\"steps\"]:", message["content"]["steps"])
                        image_paths = []
                        for step in message["content"]["steps"]:
                            image_paths.append(step["image_path"])
                        image_path_status = self.get_image_path_status(image_paths)
                        for step in message["content"]["steps"]:
                            if image_path_status.get(step["image_path"]):
                                step["image_status"] = image_path_status.get(step["image_path"])
                        print("After updating message[\"steps\"]:", message["content"]["steps"])
                return conversation.messages
        return []

    def get_recipe_conversation_title(self, username:str, recipe_conversation_id:int):
        with Session(self.engine) as session:
            statement = select(RecipeConversation).where(
                                    RecipeConversation.username == username,
                                                RecipeConversation.id == recipe_conversation_id)
            results = session.exec(statement).all()
            for conversation in results:
                print(f"{conversation.id}: {conversation.title}")
                return conversation.title
        return DEFAULT_TITLE

    def add_recipe_conversation(self, username:str, recipe_conversation_id:int, new_messages:list):
        messages = self.get_recipe_conversation_messages(username, recipe_conversation_id)
        all_messages = messages
        for message in new_messages:
            all_messages.append(message.model_dump())
        with Session(self.engine) as session:
            statement = select(RecipeConversation).where(
                            RecipeConversation.username == username,
                            RecipeConversation.id == recipe_conversation_id
                            )
            recipe_conversation = session.exec(statement).first()
            if recipe_conversation:
                recipe_conversation.messages = all_messages
                session.add(recipe_conversation)
                session.commit()
                session.refresh(recipe_conversation)
                print(f"\nUpdated {recipe_conversation.id}'s messages to {recipe_conversation.messages}")
                return recipe_conversation_id
        return None

    def update_recipe_conversation_title(self, username:str, recipe_conversation_id:int, title:str):
        with Session(self.engine) as session:
            statement = select(RecipeConversation).where(
                RecipeConversation.username == username,
                RecipeConversation.id == recipe_conversation_id
            )
            recipe_conversation = session.exec(statement).first()
            if recipe_conversation:
                recipe_conversation.title = title
                session.add(recipe_conversation)
                session.commit()
                session.refresh(recipe_conversation)
                print(f"\nUpdated {recipe_conversation.id}'s title to {recipe_conversation.title}")
                return recipe_conversation_id
        return None

    def get_recipe_conversation_list(self, username):
        conversation_list = []
        with Session(self.engine) as session:
            statement = select(RecipeConversation).where(RecipeConversation.username == username)
            results = session.exec(statement).all()
            for recipe_conversation in results:
                print(f"{recipe_conversation.id}: {recipe_conversation.title} ")
                conversation_list.append({"id": recipe_conversation.id, "title": recipe_conversation.title})
        return conversation_list

    def get_timestamp_image_paths(self, username, recipe_conversation_id, message_id, image_status="extracting"):
        timestamp_image_paths = []
        with (Session(self.engine) as session):
            statement = select(RecipeConversation).where(
                RecipeConversation.username == username,
                RecipeConversation.id == recipe_conversation_id
            )
            recipe_conversation = session.exec(statement).first()
            if recipe_conversation and recipe_conversation.messages:
                for message in recipe_conversation.messages:
                    if message["mid"] == message_id:
                        image_paths = []
                        for step in message["content"]["steps"]:
                            image_paths.append(step["image_path"])
                        image_path_status = self.get_image_path_status(image_paths)
                        print("image_path_status:", image_path_status)
                        for step in message["content"]["steps"]:
                            print("step[image_path]:", step["image_path"])
                            if image_path_status.get(step["image_path"]) is None or image_path_status[step["image_path"]] == image_status:
                                timestamp_image_paths.append([step["timestamp"], step["image_path"]])
        return timestamp_image_paths

    def insert_recipe_step_image(self, recipe_content : RecipeContent) -> int:
        try:
            with Session(self.engine) as session:
                row_count = 0
                image_paths = []
                for step in recipe_content.steps:
                    image_paths.append(step.image_path)
                image_path_status = self.get_image_path_status(image_paths)
                for step in recipe_content.steps:
                    if image_path_status.get(step.image_path) is None:
                        recipe_step_image = RecipeStepImage(image_path=step.image_path, image_status=step.image_status)
                        session.add(recipe_step_image)
                        row_count += 1
                session.commit()
                print(f"Successfully inserted {row_count} recipe_step_image")
                return row_count
        except Exception as e:
            print("Failed to insert recipe_step_image:", e)
            return -1

    def update_image_status(self, image_path, image_status) -> bool:
        with Session(self.engine) as session:
            statement = select(RecipeStepImage).where(
                RecipeStepImage.image_path == image_path
            )
            recipe_step_image = session.exec(statement).first()
            if recipe_step_image:
                recipe_step_image.image_status = image_status
                session.add(recipe_step_image)
                session.commit()
                session.refresh(recipe_step_image)
                print(f"\nUpdated {recipe_step_image.image_path}'s status to {recipe_step_image.image_status}")
                return True
        return False

if __name__ == "__main__":
    relational_database = RelationalDatabase()
    new_messages_payload = Messages(messages=[])
    new_messages_payload.messages.append(TextMessage(frm="ai", mtype="text", content=TextContent(text="Hello World 2151")))
    relational_database.add_recipe_conversation(username="guest12345", recipe_conversation_id=3, new_messages=new_messages_payload)
