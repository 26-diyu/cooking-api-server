from cooking_api_server.data_model import RecipeMessage, TextMessage, TextContent
from cooking_api_server.intent_classifier import IMPROVE_RECIPE_PROMPT, SEND_LINK_PROMPT
from cooking_api_server.relational_database import RelationalDatabase, RecipeConversation
from cooking_api_server.youtube_client import YouTubeError
from cooking_api_server.youtube_util import YouTubeUtil, describe_missing_video, find_latest_video_url
from cooking_api_server.recipe_language_model import RecipeLLM

class RecipeGenerator:
    def __init__(self, base_path):
        self.relational_database = RelationalDatabase.get_instance()
        self.youtube_util = YouTubeUtil()
        self.recipe_llm = RecipeLLM(base_path=base_path)

    def _ask_for_link(self, username: str, recipe_conversation_id: int, *problems: str) -> RecipeConversation:
        messages = [TextMessage(frm="ai", content=TextContent(text=text)) for text in (*problems, SEND_LINK_PROMPT)]
        self.relational_database.add_recipe_conversation(username, recipe_conversation_id, messages)
        title = self.relational_database.get_recipe_conversation_title(username, recipe_conversation_id)
        return RecipeConversation(id=recipe_conversation_id, title=title, messages=messages)

    def generate_recipe(self, username:str, recipe_conversation_id:int, messages:list,
                        for_improvement:bool=False) -> RecipeConversation:
        """for_improvement: the user asked to improve a recipe that does not exist yet"""
        response_messages = []
        video_url = find_latest_video_url(messages)
        if video_url is None:
            problems = ["There is no recipe to improve yet."] if for_improvement else describe_missing_video(messages)
            return self._ask_for_link(username, recipe_conversation_id, *problems)
        try:
            transcript = self.youtube_util.load_transcript(self.relational_database, video_url)
        except YouTubeError as e:
            return self._ask_for_link(username, recipe_conversation_id, str(e))
        recipe_content = self.recipe_llm.extract_key_steps(transcript)
        print("recipe_content:", recipe_content)
        if not recipe_content.steps:
            return self._ask_for_link(username, recipe_conversation_id,
                                      "Sorry, I couldn't find any cooking steps in this video.")
        print("inserting recipe_step_image_status ...")
        row_count = self.relational_database.insert_recipe_step_image(recipe_content)
        print("inserted recipe_step_image_status row count:", row_count)
        recipe_message = RecipeMessage(frm="ai", content=recipe_content)
        print("recipe_message:", recipe_message)
        response_messages.append(recipe_message)
        if for_improvement:
            response_messages.append(TextMessage(frm="ai", content=TextContent(
                text="There was no recipe to improve yet, so I generated it first.")))
        improve_recipe_prompt_message = TextMessage(frm="ai",
                                                content=TextContent(text=IMPROVE_RECIPE_PROMPT))
        response_messages.append(improve_recipe_prompt_message)
        print("response_payload:", response_messages)
        recipe_conversation_id = self.relational_database.add_recipe_conversation(username, recipe_conversation_id, response_messages)
        print("recipe_conversation_id:", recipe_conversation_id)
        #self.youtube_util.download_key_frames(recipe_content, video_url)
        title = self.recipe_llm.generate_title(video_url)
        if title:
            self.relational_database.update_recipe_conversation_title(username, recipe_conversation_id, title)
            recipe_conversation = RecipeConversation(id=recipe_conversation_id, title=title,
                                                     messages=response_messages)
        else:
            recipe_conversation = RecipeConversation(id=recipe_conversation_id,
                                                     messages=response_messages)
        return recipe_conversation

