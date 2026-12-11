from cooking_api_server.data_model import Messages, RecipeMessage, TextMessage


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
