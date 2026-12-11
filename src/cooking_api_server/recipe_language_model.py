import math
import os
import re
import time
import traceback

from cooking_api_server.data_model import Transcript, RecipeContent, RecipeStep
from langchain_ollama import ChatOllama
from langchain_core.exceptions import OutputParserException
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

from cooking_api_server.relational_database import RelationalDatabase
from cooking_api_server.youtube_client import YouTubeError, fetch_video_info
from cooking_api_server.youtube_util import YouTubeUtil

# Ollama silently drops text beyond the model's context (4096 tokens by default)
MAX_TEXT_LENGTH = 8000
# Timestamps need more tokens than words, and the list of steps is longer than that of ingredients
MAX_TRANSCRIPT_LENGTH = 5000
MAX_STEPS = 15
# The model sometimes repeats itself endlessly; the answer is then cut off and the complete part is used
MAX_OUTPUT_TOKENS = 1000

def split_text(text, max_length=MAX_TEXT_LENGTH) -> list:
    """Split at line breaks into parts of similar size, of about max_length at most."""
    count = max(1, math.ceil(len(text) / max_length))
    parts = [""] * count
    position = 0
    for line in text.splitlines(keepends=True):
        parts[position * count // len(text)] += line
        position += len(line)
    return [part for part in parts if part] or [""]

class RecipeLLM:
    def __init__(self, base_path=None):
        self.llm = ChatOllama(model="llama3.2", temperature=0, keep_alive="30m", num_predict=MAX_OUTPUT_TOKENS)
        self.relational_database = RelationalDatabase.get_instance()
        self.base_path = base_path
        self.youtube_util = YouTubeUtil()

    def get_video_description(self, video_url) -> str:
        if video_url is None or video_url == "":
            return ""
        ydl_opts = {
            'extractor_args': {
                'youtube': {
                    'player_client': ['ios', 'android'],
                }
            },
            'concurrent_fragment_downloads': 4,
            'outtmpl': '%(title)s.%(ext)s',
            'format': 'bestvideo[ext=mp4]/best[ext=mp4]/best',
            'quiet': True,
            'no_warnings': True
        }
        try:
            info = fetch_video_info(video_url, ydl_opts)
        except YouTubeError:
            # Callers fall back to the stored transcript
            return ""
        video_description = info.get('description', 'video')
        print("video_description:", video_description)
        return video_description

    def extract_key_steps(self, transcript:Transcript) -> RecipeContent:
        transcript_text = ""
        for timestamp_text in transcript.get("timestamp_texts", []):
            timestamp = timestamp_text.get('timestamp', 0.0)
            text = timestamp_text.get('text', "")
            transcript_text += f"[{timestamp:.2f}s]: {text}\n"
        print(transcript_text)
        system_prompt = """
        You are an expert culinary assistant. Your goal is to parse a raw video transcript and extract the definitive, step-by-step cooking instructions for a recipe.

        Follow these strict guidelines:
        1. FOCUS ON ACTIONS: Extract steps that involve physical cooking actions (e.g., heating a pan, adding ingredients, adjusting flame, blending, plating).
        2. FILTER OUT NOISE: Ignore conversational filler, background talk, anecdotes, or repetitive instructions. 
        3. PRESERVE TIMESTAMPS: Keep the exact timestamp provided in the transcript for each step so users can reference the video.
        4. LIMIT NUMBER OF OUTPUT STEPS: Limit the number of output steps to at most {max_steps}
        
        ### INSTRUCTIONS FOR YOUR OUTPUT:
        You must respond ONLY with a valid JSON object. Do not include any conversational filler, markdown formatting (like ```json), or text outside the JSON object. 

        The JSON structure must match this exactly:
        {{
          "description": "One sentence description about the steps",
          "steps": "The list of steps with each step should follow this format: ["Timestamp", "Step-description"]"
        }}
        """
        # 2. Define the prompt structure
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_prompt),
            ("user", "Here is the raw transcript to analyze:\n\n{transcript}")
        ])
        # Chain them together
        chain = prompt | self.llm | JsonOutputParser()
        description = ""
        steps = []
        parts = split_text(transcript_text, MAX_TRANSCRIPT_LENGTH)
        # Each part gets its share of the steps, so that the whole video is covered
        max_steps_per_part = max(3, math.ceil(MAX_STEPS / len(parts)))
        for part in parts:
            start_time = time.time()
            try:
                response = chain.invoke({"transcript": part, "max_steps": max_steps_per_part})
            except OutputParserException as e:
                print("Skipping a part of the transcript:", e)
                continue
            print("Time taken to generate key steps (seconds) ", (time.time() - start_time))
            print(response)
            if not isinstance(response, dict):
                continue
            description = description or response.get("description", "")
            part_timestamps = [float(seconds) for seconds in re.findall(r"^\[([\d.]+)s\]:", part, re.MULTILINE)]
            part_steps = self._parse_steps(response.get("steps") or [], part_timestamps, steps)
            steps += self._limit_steps(part_steps, max_steps_per_part)
        steps = self._limit_steps(steps, MAX_STEPS)

        print("KEY STEPS")
        recipe_content = RecipeContent(description=description, steps=[])
        output_dir = f'data/{transcript.get("video_id")}/key-frames'
        for seconds, step_description in steps:
            print(f"seconds: {seconds}, step_description: {step_description}")
            image_path = f"{output_dir}/frame_at_{seconds}s.jpg"
            if os.path.exists(f"{self.base_path}/{image_path}"):
                image_status = "extracted"
            else:
                image_status = "extracting"
            recipe_content.steps.append(RecipeStep(timestamp=seconds, description=step_description,
                                                   image_path=image_path, image_status=image_status))
        return recipe_content

    def _parse_steps(self, raw_steps, transcript_timestamps, previous_steps) -> list:
        """Convert the model's answer to (seconds, description), without invalid and repeated steps."""
        timestamps = {seconds for seconds, _ in previous_steps}
        descriptions = {description.lower() for _, description in previous_steps}
        steps = []
        for raw_step in raw_steps:
            try:
                seconds, description = raw_step
                seconds = float(str(seconds).strip().strip('"[]').rstrip('s'))
                # The model sometimes makes up a timestamp
                seconds = min(transcript_timestamps, key=lambda timestamp: abs(timestamp - seconds))
                description = str(description).strip()
            except (TypeError, ValueError):
                print(f"Skipping invalid step: {raw_step}")
                continue
            if seconds in timestamps or description.lower() in descriptions:
                print(f"Skipping repeated step: {raw_step}")
                continue
            timestamps.add(seconds)
            descriptions.add(description.lower())
            steps.append((seconds, description))
        return steps

    def _limit_steps(self, steps, max_steps) -> list:
        """
        Reduce the number of steps, keeping the whole recipe from start to finish.

        Neighboring steps are grouped and the model chooses one of each group. Choosing from
        all steps at once does not work: the model then keeps the first ones and drops the end.
        """
        if len(steps) <= max_steps:
            return steps
        prompt = ChatPromptTemplate.from_messages([
            ("system", """
        You get a few numbered steps of a recipe. Which single step matters most for cooking the dish?
        Prefer a concrete cooking action over remarks, tips and repetitions.
        You must respond ONLY with a valid JSON object: {{"step": number}}
        """),
            ("user", "{steps}")
        ])
        chain = prompt | self.llm | JsonOutputParser()
        chosen_steps = []
        for i in range(max_steps):
            group = steps[i * len(steps) // max_steps:(i + 1) * len(steps) // max_steps]
            chosen = 1
            if len(group) > 1:
                numbered_steps = "\n".join(f"{n}. {description}" for n, (_, description) in enumerate(group, start=1))
                try:
                    chosen = int(chain.invoke({"steps": numbered_steps})["step"])
                except (OutputParserException, KeyError, TypeError, ValueError) as e:
                    print("Failed to choose a step:", e)
            chosen_steps.append(group[chosen - 1] if 1 <= chosen <= len(group) else group[0])
        return chosen_steps

    def generate_title(self, video_url) -> str:
        print("Generating title ...")
        video_description = self.get_video_description(video_url)
        if video_description and video_description != "" and len(video_description) > 100:
            text = video_description
        else:
            try:
                transcript = self.youtube_util.load_transcript(self.relational_database, video_url)
            except YouTubeError:
                return ""
            transcript_text = ""
            for timestamp_text in transcript["timestamp_texts"]:
                transcript_text += timestamp_text["text"] + "\n"
            print("transcript text: ", transcript_text)
            text = transcript_text
        system_prompt = """
                You are an expert culinary assistant. Your goal is to parse a raw video transcript or a video description and come up with the definition or the title for the recipe.
                Follow these strict guidelines:
                1. LENGTH OF THE TITLE: MAXIMUM 4 WORDS UPTO 50 characters
                ### INSTRUCTIONS FOR YOUR OUTPUT:
                You must respond ONLY with a valid JSON object. Do not include any conversational filler, markdown formatting (like ```json), or text outside the JSON object. 

                The JSON structure must match this exactly:
                {{
                  "title": "The title of the recipe up to 4 words."
                }}
                """
        # 2. Define the prompt structure
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_prompt),
            ("user", "Here is the raw transcript or video description to analyze:\n\n{text}")
        ])
        try:
            # Chain them together
            chain = prompt | self.llm | JsonOutputParser()
            response = chain.invoke({"text": text[:MAX_TEXT_LENGTH]})
            print("response:", response)
            return response["title"]
        except:
            print("Something went wrong while generating the title")
            traceback.print_exc()
            return ""

    def extract_ingredients(self, video_url) -> list:
        video_description = self.get_video_description(video_url)
        if video_description and video_description.lower().find("ingredient") != -1:
            text = video_description
        else:
            transcript = self.youtube_util.load_transcript(self.relational_database, video_url)
            transcript_text = ""
            for timestamp_text in transcript["timestamp_texts"]:
                transcript_text += timestamp_text["text"] + "\n"
            print("transcript text: ", transcript_text)
            text = transcript_text
        system_prompt = """
                    You are an expert culinary assistant. Your goal is to parse a text and come up with the ingredients with the quantity for the recipe.
                    Follow these strict guidelines:
                    1. INGREDIENTS ACCOMPANY BY THE QUANTITY e.g., 2 tbsp butter, 2 cups milk
                    ### INSTRUCTIONS FOR YOUR OUTPUT:
                    You must respond ONLY with a valid JSON object. Do not include any conversational filler, markdown formatting (like ```json), or text outside the JSON object. 

                    The JSON structure must match this exactly:
                    {{
                      "ingredients": ["ingredient1", "ingredient2", "ingredient3"...]
                    }}
                    """
        # 2. Define the prompt structure
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_prompt),
            ("user", "Here is the text to analyze:\n\n{text}")
        ])
        # Chain them together
        chain = prompt | self.llm | JsonOutputParser()
        ingredients = []
        for part in split_text(text):
            response = chain.invoke({"text": part})
            print(response)
            already_listed = {ingredient.lower() for ingredient in ingredients}
            ingredients += [i for i in response["ingredients"] if i.lower() not in already_listed]
        return ingredients

if __name__ == "__main__":
    video_id = "5de_BWIBnGk"
    relational_database = RelationalDatabase.get_instance()
    transcript_response = relational_database.get_transcript(video_id=video_id)
    print(transcript_response)
    recipe_llm = RecipeLLM()
    #recipe_llm.extract_key_steps(transcript_response)
    video_url = "https://www.youtube.com/watch?v=EbpSHiRRK7I"
    print("title")
    print(recipe_llm.generate_title(video_url))
    print("ingredients")
    print(recipe_llm.extract_ingredients(video_url))
