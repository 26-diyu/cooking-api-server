import pytest

from cooking_api_server.data_model import (
    ImprovedRecipeMessage,
    IngredientMessage,
    Messages,
    RecipeMessage,
    TextMessage,
)


def test_messages_are_parsed_by_mtype():
    parsed = Messages.model_validate(
        {
            "messages": [
                {"frm": "user", "mtype": "text", "content": {"text": "hi"}},
                {"frm": "ai", "mtype": "recipe", "content": {"steps": [{"timestamp": 1.5}]}},
            ]
        }
    )
    text, recipe = parsed.messages
    assert isinstance(text, TextMessage)
    assert text.content.text == "hi"
    assert isinstance(recipe, RecipeMessage)
    assert recipe.content.steps[0].timestamp == 1.5


@pytest.mark.parametrize(
    "message_type", [RecipeMessage, ImprovedRecipeMessage, IngredientMessage, TextMessage]
)
def test_each_message_gets_its_own_id(message_type):
    first, second = message_type(), message_type()
    assert first.mid
    assert first.mid != second.mid


def test_existing_message_id_is_kept():
    payload = {"messages": [{"mid": "abc", "mtype": "text", "content": {"text": "hi"}}]}
    assert Messages.model_validate(payload).messages[0].mid == "abc"
