import json
import re

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from cooking_api_server.recipe_language_model import (
    MAX_STEPS,
    MAX_TEXT_LENGTH,
    MAX_TRANSCRIPT_LENGTH,
    RecipeLLM,
    split_text,
)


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
    assert len(parts) == 4
    # similar sizes: a tiny last part would be asked for as many steps as the others
    assert max(map(len, parts)) - min(map(len, parts)) < 20
    assert split_text("") == [""]


@pytest.fixture
def key_steps(database):
    """Extract steps with a fake model, whose answer to a part of the transcript is answer(lines)."""

    def key_steps(line_count, answer, choice='{"step": 2}'):
        calls = []

        def model(prompt):
            content = prompt.to_messages()[-1].content
            lines = re.findall(r"\[([\d.]+)s\]: (.*)", content)
            if not lines:
                return AIMessage(choice)
            calls.append(lines)
            result = answer(lines)
            return AIMessage(result if isinstance(result, str) else json.dumps({"description": "d", "steps": result}))

        recipe_llm = RecipeLLM()
        recipe_llm.llm = RunnableLambda(model)
        transcript = {
            "video_id": "v",
            "timestamp_texts": [{"timestamp": i * 2.5, "text": f"step {i}"} for i in range(line_count)],
        }
        steps = recipe_llm.extract_key_steps(transcript).steps
        return [(step.timestamp, step.description) for step in steps], calls

    return key_steps


@pytest.mark.parametrize("line_count", [16, 100, 2000])
@pytest.mark.parametrize("choice", ['{"step": 2}', '{"step": 99}', '{"step": "?"}', "no json"])
def test_steps_are_limited_and_cover_the_whole_video(key_steps, line_count, choice):
    steps, calls = key_steps(line_count, lambda lines: [[f"{s}s", text] for s, text in lines], choice)
    assert len(steps) == MAX_STEPS
    assert steps == sorted(steps)
    end = (line_count - 1) * 2.5
    assert steps[0][0] <= end * 0.1
    assert steps[-1][0] >= end * 0.85
    assert (len(calls) > 1) == (line_count * 18 > MAX_TRANSCRIPT_LENGTH)


def test_few_steps_are_kept_unchanged(key_steps):
    steps, _ = key_steps(10, lambda lines: [["2.5s", "Chop"], [5.0, "Fry"], ["2.5s", "again"], ["7.5", "chop"], "junk"])
    assert steps == [(2.5, "Chop"), (5.0, "Fry")]


def test_invented_timestamps_are_moved_to_the_transcript(key_steps):
    assert key_steps(10, lambda lines: [["6s", "Fry"], ["900s", "Serve"]])[0] == [(5.0, "Fry"), (22.5, "Serve")]


def test_invalid_answer_for_one_part_is_skipped(key_steps):
    def answer(lines):
        return "Sorry, no." if lines[0][0] == "0.00" else [[lines[-1][0], lines[-1][1]]]

    steps, calls = key_steps(1000, answer)
    assert len(steps) == len(calls) - 1 > 0


def test_answer_that_was_cut_off_is_used(key_steps):
    steps, _ = key_steps(10, lambda lines: '{"description": "d", "steps": [["2.5s", "Chop"], ["5.0s", "Fr')
    assert steps[0] == (2.5, "Chop")


def test_no_usable_answer(key_steps):
    assert key_steps(10, lambda lines: "Sorry, no.")[0] == []
