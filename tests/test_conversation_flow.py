"""A conversation can start with the ingredients or with the recipe."""
import pytest

from cooking_api_server.data_model import (
    RecipeContent,
    RecipeMessage,
    RecipeStep,
    TextContent,
    TextMessage,
    TimestampText,
    Transcript,
)
from cooking_api_server.ingredient_extractor import IngredientExtractor
from cooking_api_server.intent_classifier import (
    GENERATE_RECIPE_PROMPT,
    GREETING,
    IMPROVE_RECIPE_PROMPT,
    LIST_INGREDIENTS_PROMPT,
    SEND_LINK_FOR_INGREDIENTS_PROMPT,
    SEND_LINK_PROMPT,
    HybridIntentClassifier,
    IntentClassification,
    IntentEnum,
)
from cooking_api_server.recipe_generator import RecipeGenerator
from cooking_api_server.recipe_improver import RecipeImprover
from cooking_api_server.recipe_language_model import RecipeLLM
from cooking_api_server.relational_database import DEFAULT_TITLE
from cooking_api_server.youtube_util import YouTubeUtil

URL = "https://www.youtube.com/watch?v=abcdefghij1"
NEW_URL = "https://www.youtube.com/watch?v=abcdefghij2"


def recipe(video_id="abcdefghij1"):
    step = RecipeStep(image_path=f"data/{video_id}/key-frames/frame_at_1.0s.jpg")
    return RecipeMessage(frm="ai", content=RecipeContent(steps=[step])).model_dump()


def text(value):
    return TextMessage(content=TextContent(text=value)).model_dump()


@pytest.fixture
def llm(monkeypatch):
    calls = []
    monkeypatch.setattr(RecipeLLM, "extract_ingredients", lambda self, url: calls.append(url) or ["salt"])
    monkeypatch.setattr(RecipeLLM, "extract_key_steps", lambda self, transcript: RecipeContent(steps=[RecipeStep()]))
    monkeypatch.setattr(RecipeLLM, "generate_title", lambda self, url: "Easy Samosa")
    return calls


def test_start_with_ingredients_names_the_conversation_and_offers_the_recipe(database, llm):
    database.get_recipe_conversation_title.return_value = DEFAULT_TITLE
    messages = [text(GREETING), text(f"ingredients of {URL} please")]
    conversation = IngredientExtractor().extract_ingredients("alice", 7, messages)

    ingredients, offer = conversation.messages
    assert ingredients.content.ingredients == ["salt"]
    assert offer.content.text == GENERATE_RECIPE_PROMPT
    assert conversation.title == "Easy Samosa"
    database.update_recipe_conversation_title.assert_called_once_with("alice", 7, "Easy Samosa")


def test_recipe_is_not_offered_again_when_it_exists(database, llm):
    messages = [text(URL), recipe(), text(LIST_INGREDIENTS_PROMPT), text("yes")]
    conversation = IngredientExtractor().extract_ingredients("alice", 7, messages)
    assert [m.mtype for m in conversation.messages] == ["ingredient"]
    assert conversation.title == "Samosa"


def test_recipe_is_offered_for_a_new_link_after_an_older_recipe(database, llm):
    messages = [text(URL), recipe(), text(f"ingredients of {NEW_URL}")]
    conversation = IngredientExtractor().extract_ingredients("alice", 7, messages)
    assert llm == [NEW_URL]
    assert [m.mtype for m in conversation.messages] == ["ingredient", "text"]


def test_recipe_after_ingredients_uses_the_link_sent_earlier(database, llm, monkeypatch):
    fetched = []

    def load(self, relational_database, url):
        fetched.append(url)
        return {}

    monkeypatch.setattr(YouTubeUtil, "load_transcript", load)
    messages = [text(f"ingredients of {URL}"), text(GENERATE_RECIPE_PROMPT), text("yes")]
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, messages)
    assert fetched == [URL]
    assert [m.mtype for m in conversation.messages] == ["recipe", "text"]


@pytest.fixture
def improve(database, llm, monkeypatch):
    """Improve a recipe and return the reply and the videos for which a recipe was generated."""
    generated = []
    monkeypatch.setattr(YouTubeUtil, "load_transcript", lambda self, database, url: generated.append(url) or {})
    monkeypatch.setattr(RecipeImprover, "classify_images", lambda self, paths: {})

    def improve(*messages):
        reply = RecipeImprover(base_path="").improve_recipe("alice", 7, list(messages)).messages
        database.add_recipe_conversation.assert_called_once_with("alice", 7, reply)
        return reply, generated

    return improve


@pytest.mark.parametrize(
    "messages",
    [
        [text(f"improve the recipe {URL}")],
        [text(f"ingredients of {URL}"), text(GENERATE_RECIPE_PROMPT), text("improve the recipe")],
        [text(NEW_URL), recipe("abcdefghij2"), text(f"improve the recipe of {URL}")],
    ],
)
def test_missing_recipe_is_generated_before_improving_it(improve, messages):
    reply, generated = improve(*messages)
    assert generated == [URL]
    assert [m.mtype for m in reply] == ["recipe", "text", "text"]
    assert "generated it first" in reply[1].content.text
    assert reply[2].content.text == IMPROVE_RECIPE_PROMPT


@pytest.mark.parametrize("request_text", ["yes", f"improve the recipe of {URL}"])
def test_existing_recipe_is_improved(improve, request_text):
    reply, generated = improve(text(URL), recipe(), text(IMPROVE_RECIPE_PROMPT), text(request_text))
    assert generated == []
    assert [m.mtype for m in reply] == ["improved-recipe", "text"]


def test_the_recipe_of_the_requested_video_is_improved(improve):
    reply, _ = improve(text(URL), recipe(), text(NEW_URL), recipe("abcdefghij2"), text(f"improve {URL}"))
    assert "abcdefghij1" in reply[0].content.steps[0]["image_path"]


def test_video_without_cooking_steps(database, llm, monkeypatch):
    monkeypatch.setattr(YouTubeUtil, "load_transcript", lambda self, relational_database, url: {})
    monkeypatch.setattr(RecipeLLM, "extract_key_steps", lambda self, transcript: RecipeContent())
    conversation = RecipeGenerator(base_path="").generate_recipe("alice", 7, [text(URL)])
    assert "couldn't find any cooking steps" in conversation.messages[0].content.text
    assert conversation.messages[1].content.text == SEND_LINK_PROMPT


def test_transcript_is_fetched_and_stored_only_once(database, monkeypatch):
    transcript = Transcript(video_id="abcdefghij1", timestamp_texts=[TimestampText(timestamp=1.0, text="Chop")])
    monkeypatch.setattr(YouTubeUtil, "fetch_transcript", lambda self, url: transcript)
    assert YouTubeUtil().load_transcript(database, URL) == transcript.model_dump()
    database.insert_transcript.assert_called_once_with(transcript)

    database.get_transcript.return_value = {"video_id": "stored"}
    assert YouTubeUtil().load_transcript(database, URL) == {"video_id": "stored"}
    database.insert_transcript.assert_called_once()


@pytest.fixture
def classifier(monkeypatch):
    """A classifier whose models recognize nothing, leaving only the rules."""
    unknown = IntentClassification(intent=IntentEnum.UNKNOWN, confidence=0.5)
    monkeypatch.setattr(HybridIntentClassifier, "_classify_via_vector_search", lambda self, message: None)
    monkeypatch.setattr(HybridIntentClassifier, "_classify_via_llm", lambda self, message, previous: unknown)
    return HybridIntentClassifier.__new__(HybridIntentClassifier)


@pytest.mark.parametrize(
    ("previous", "message", "intent"),
    [
        (GREETING, URL, IntentEnum.GENERATE_RECIPE),
        (SEND_LINK_PROMPT, URL, IntentEnum.GENERATE_RECIPE),
        (SEND_LINK_FOR_INGREDIENTS_PROMPT, URL, IntentEnum.EXTRACT_INGREDIENTS),
        (SEND_LINK_FOR_INGREDIENTS_PROMPT, f"here you are {URL}", IntentEnum.EXTRACT_INGREDIENTS),
        (GENERATE_RECIPE_PROMPT, "Yes please!", IntentEnum.GENERATE_RECIPE),
        (IMPROVE_RECIPE_PROMPT, "Sure, go ahead", IntentEnum.IMPROVE_RECIPE),
        (LIST_INGREDIENTS_PROMPT, "yes", IntentEnum.EXTRACT_INGREDIENTS),
        (IMPROVE_RECIPE_PROMPT, "No, thank you", IntentEnum.UNKNOWN),
        (GREETING, "yes", IntentEnum.UNKNOWN),
        ("", "", IntentEnum.UNKNOWN),
    ],
)
def test_replies_that_depend_on_the_question(classifier, previous, message, intent):
    assert classifier.classify(message, previous).intent == intent


def test_the_users_own_words_win_over_the_question(classifier, monkeypatch):
    seen = []
    ingredients = IntentClassification(intent=IntentEnum.EXTRACT_INGREDIENTS, confidence=0.9)
    monkeypatch.setattr(
        HybridIntentClassifier, "_classify_via_vector_search", lambda self, message: seen.append(message) or ingredients
    )
    assert classifier.classify(f"list the ingredients {URL}", IMPROVE_RECIPE_PROMPT) == ingredients
    assert seen == ["list the ingredients"]
