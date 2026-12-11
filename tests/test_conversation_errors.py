"""Failures must be answered, and stored, as a chat message rather than an HTTP 500."""
from unittest.mock import create_autospec

import pytest

from cooking_api_server.data_model import TextContent, TextMessage
from cooking_api_server.ingredient_extractor import IngredientExtractor
from cooking_api_server.intent_classifier import LIST_INGREDIENTS_PROMPT, SEND_LINK_PROMPT
from cooking_api_server.recipe_generator import RecipeGenerator
from cooking_api_server.recipe_improver import RecipeImprover
from cooking_api_server.recipe_language_model import RecipeLLM
from cooking_api_server.relational_database import RelationalDatabase
from cooking_api_server.youtube_client import YouTubeError
from cooking_api_server.youtube_util import YouTubeUtil

URL = "https://www.youtube.com/watch?v=abc123"


@pytest.fixture
def database(monkeypatch):
    # autospec also checks that methods are called with the right arguments
    database = create_autospec(RelationalDatabase, instance=True)
    database.get_transcript.return_value = None
    database.get_recipe_conversation_title.return_value = "Samosa"
    database.add_recipe_conversation.side_effect = lambda username, conversation_id, messages: conversation_id
    monkeypatch.setattr(RelationalDatabase, "get_instance", lambda: database)
    return database


def assert_replied(database, conversation, text, prompt=SEND_LINK_PROMPT):
    assert conversation.id == 7
    assert [m.mtype for m in conversation.messages] == ["text", "text"]
    assert text in conversation.messages[0].content.text
    assert conversation.messages[1].content.text == prompt
    database.add_recipe_conversation.assert_called_once_with("alice", 7, conversation.messages)


def user_message(text):
    return TextMessage(frm="user", content=TextContent(text=text))


def test_generate_without_url(database):
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [user_message("samosa please")])
    assert_replied(database, conversation, "No valid YouTube URL found")


def test_generate_when_youtube_fails(database, monkeypatch):
    def fail(self, url):
        raise YouTubeError("YouTube is down.")

    monkeypatch.setattr(YouTubeUtil, "fetch_transcript", fail)
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [user_message(URL)])
    assert_replied(database, conversation, "YouTube is down.")
    database.insert_transcript.assert_not_called()


def test_improve_without_recipe(database):
    messages = [user_message("improve it").model_dump()]
    conversation = RecipeImprover().improve_recipe("alice", 7, messages)
    assert_replied(database, conversation, "No generated recipe found")


def test_ingredients_when_youtube_fails_and_no_transcript_is_stored(database, monkeypatch):
    monkeypatch.setattr(RecipeLLM, "get_video_description", lambda self, url: "")
    conversation = IngredientExtractor().extract_ingredients("alice", 7, [user_message(URL).model_dump()])
    assert_replied(database, conversation, "couldn't get this video", LIST_INGREDIENTS_PROMPT)


def test_ingredients_use_the_most_recent_link(database, monkeypatch):
    urls = []
    monkeypatch.setattr(RecipeLLM, "extract_ingredients", lambda self, url: urls.append(url) or ["salt"])
    messages = [user_message(text).model_dump() for text in (URL, URL + "new", "Yes please")]
    IngredientExtractor().extract_ingredients("alice", 7, messages)
    assert urls == [URL + "new"]


def test_failed_frame_download_is_reported(main_module, monkeypatch, tmp_path):
    def fail(url, options):
        raise YouTubeError("YouTube is down.")

    monkeypatch.setattr(main_module, "download_video", fail)
    assert main_module.extract_frame_at_timestamp(URL, 1.0, str(tmp_path / "frame.jpg")) is False
