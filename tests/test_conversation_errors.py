"""Failures must be answered, and stored, as a chat message rather than an HTTP 500."""
import pytest

from cooking_api_server.data_model import TextContent, TextMessage
from cooking_api_server.ingredient_extractor import IngredientExtractor
from cooking_api_server.intent_classifier import SEND_LINK_FOR_INGREDIENTS_PROMPT, SEND_LINK_PROMPT
from cooking_api_server.recipe_generator import RecipeGenerator
from cooking_api_server.recipe_improver import RecipeImprover
from cooking_api_server.recipe_language_model import RecipeLLM
from cooking_api_server.youtube_client import YouTubeError
from cooking_api_server.youtube_util import YouTubeUtil

URL = "https://www.youtube.com/watch?v=abcdefghij1"
NEW_URL = "https://www.youtube.com/watch?v=abcdefghij2"


OTHER_LINKS = ["https://www.youtube.com/@some-channel", "youtube.com/playlist?list=PL1", "https://example.com/video"]


def assert_replied(database, conversation, text, prompt=SEND_LINK_PROMPT):
    assert conversation.id == 7
    assert [m.mtype for m in conversation.messages] == ["text", "text"]
    assert text in conversation.messages[0].content.text
    assert conversation.messages[1].content.text == prompt
    database.add_recipe_conversation.assert_called_once_with("alice", 7, conversation.messages)


def user_message(text):
    return TextMessage(frm="user", content=TextContent(text=text)).model_dump()


def assert_only_asked_for_link(database, conversation, prompt):
    assert [m.content.text for m in conversation.messages] == [prompt]
    database.add_recipe_conversation.assert_called_once_with("alice", 7, conversation.messages)


def test_generate_without_url(database):
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [user_message("samosa please")])
    assert_only_asked_for_link(database, conversation, SEND_LINK_PROMPT)


@pytest.mark.parametrize("link", OTHER_LINKS)
def test_generate_with_a_link_that_is_not_a_video(database, link):
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [user_message(f"recipe of {link}")])
    assert_replied(database, conversation, "No valid YouTube URL found")


def test_generate_when_youtube_fails(database, monkeypatch):
    def fail(self, url):
        raise YouTubeError("YouTube is down.")

    monkeypatch.setattr(YouTubeUtil, "fetch_transcript", fail)
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [user_message(URL)])
    assert_replied(database, conversation, "YouTube is down.")
    database.insert_transcript.assert_not_called()


def test_improve_without_recipe(database):
    messages = [user_message("improve it")]
    conversation = RecipeImprover(base_path="").improve_recipe("alice", 7, messages)
    assert_replied(database, conversation, "There is no recipe to improve yet.")


def test_ingredients_without_url(database):
    conversation = IngredientExtractor().extract_ingredients("alice", 7, [user_message("list the ingredients")])
    assert_only_asked_for_link(database, conversation, SEND_LINK_FOR_INGREDIENTS_PROMPT)


@pytest.mark.parametrize("link", OTHER_LINKS)
def test_ingredients_with_a_link_that_is_not_a_video(database, link):
    conversation = IngredientExtractor().extract_ingredients("alice", 7, [user_message(f"ingredients of {link}")])
    assert_replied(database, conversation, "No valid YouTube URL found", SEND_LINK_FOR_INGREDIENTS_PROMPT)


def test_ingredients_when_youtube_fails_and_no_transcript_is_stored(database, monkeypatch):
    def fail(self, url):
        raise YouTubeError("YouTube is down.")

    monkeypatch.setattr(RecipeLLM, "get_video_description", lambda self, url: "")
    monkeypatch.setattr(YouTubeUtil, "fetch_transcript", fail)
    conversation = IngredientExtractor().extract_ingredients("alice", 7, [user_message(URL)])
    assert_replied(database, conversation, "YouTube is down.", SEND_LINK_FOR_INGREDIENTS_PROMPT)


def test_failed_frame_download_is_reported(main_module, monkeypatch, tmp_path):
    def fail(url, options):
        raise YouTubeError("YouTube is down.")

    monkeypatch.setattr(main_module, "download_video", fail)
    assert main_module.extract_frame_at_timestamp(URL, 1.0, str(tmp_path / "frame.jpg")) is False
