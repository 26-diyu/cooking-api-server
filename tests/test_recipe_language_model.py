import json

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from cooking_api_server.recipe_language_model import MAX_TEXT_LENGTH, RecipeLLM, split_text


@pytest.fixture
def extract(database, monkeypatch):
    """Extract ingredients with a fake model that finds every line starting with '- '."""
    prompts = []

    def answer(prompt):
        prompts.append(prompt.to_messages()[-1].content)
        found = [line[2:] for line in prompts[-1].splitlines() if line.startswith("- ")]
        return AIMessage(json.dumps({"ingredients": found}))

    def extract(description):
        monkeypatch.setattr(RecipeLLM, "get_video_description", lambda self, url: description)
        recipe_llm = RecipeLLM()
        recipe_llm.llm = RunnableLambda(answer)
        return recipe_llm.extract_ingredients("url"), len(prompts)

    return extract


def test_ingredients_late_in_the_text_are_found(extract):
    description = "Ingredients:\n- 2 tbsp Oil\n" + "story\n" * 500 + "- 1 cup Paneer\n- 2 tbsp Oil\n"
    assert extract(description) == (["2 tbsp Oil", "1 cup Paneer", "2 tbsp Oil"], 1)


def test_very_long_text_is_split_and_merged_without_repeats(extract):
    description = "Ingredients:\n- Salt\n" + "story\n" * (MAX_TEXT_LENGTH // 6) + "- salt\n- Pepper\n"
    assert extract(description) == (["Salt", "Pepper"], 2)


def test_split_text_keeps_everything():
    text = "".join(f"line {i}\n" for i in range(100))
    parts = split_text(text, max_length=200)
    assert "".join(parts) == text
    assert all(len(part) <= 200 for part in parts)
    assert split_text("") == [""]
