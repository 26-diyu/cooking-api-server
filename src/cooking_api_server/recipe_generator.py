from cooking_api_server.data_model import Messages, MessageItem, RecipeMessage, TextMessage, TextContent
from cooking_api_server.intent_classifier import SEND_LINK_PROMPT
from cooking_api_server.relational_database import RelationalDatabase, RecipeConversation
from cooking_api_server.youtube_client import YouTubeError
from cooking_api_server.youtube_util import YouTubeUtil
from cooking_api_server.recipe_language_model import RecipeLLM

class RecipeGenerator:
    def __init__(self, base_path):
        self.relational_database = RelationalDatabase.get_instance()
        self.youtube_util = YouTubeUtil()
        self.recipe_llm = RecipeLLM(base_path=base_path)

    def extract_video_url(self, text):
        words = text.split()
        for word in words:
            if word.find("youtu.be") != -1 or word.find("youtube.com") != -1:
                return word
        return None

    def _ask_for_link(self, username: str, recipe_conversation_id: int, problem: str) -> RecipeConversation:
        messages = [TextMessage(frm="ai", content=TextContent(text=text)) for text in (problem, SEND_LINK_PROMPT)]
        self.relational_database.add_recipe_conversation(username, recipe_conversation_id, messages)
        title = self.relational_database.get_recipe_conversation_title(username, recipe_conversation_id)
        return RecipeConversation(id=recipe_conversation_id, title=title, messages=messages)

    def generate_recipe(self, username:str, recipe_conversation_id:int, messages:list) -> RecipeConversation:
        video_url = None
        response_messages = []
        if messages[-1].mtype == 'text':
            video_url = self.extract_video_url(messages[-1].content.text)
        if video_url is None:
            return self._ask_for_link(username, recipe_conversation_id, "No valid YouTube URL found")
        video_id = video_url.split("v=")[-1]
        transcript = self.relational_database.get_transcript(video_id=video_id)
        if transcript is None:
            try:
                transcript = self.youtube_util.fetch_transcript(video_url)
            except YouTubeError as e:
                return self._ask_for_link(username, recipe_conversation_id, str(e))
            print("transcript:", transcript)
            transcript_id = self.relational_database.insert_transcript(transcript)
            print("transcript id:", transcript_id)
            transcript = self.relational_database.get_transcript(video_id=video_id)
        else:
            print("transcript:", transcript)
        recipe_content = self.recipe_llm.extract_key_steps(transcript)
        print("recipe_content:", recipe_content)
        print("inserting recipe_step_image_status ...")
        row_count = self.relational_database.insert_recipe_step_image(recipe_content)
        print("inserted recipe_step_image_status row count:", row_count)
        recipe_message = RecipeMessage(frm="ai", content=recipe_content)
        print("recipe_message:", recipe_message)
        response_messages.append(recipe_message)
        improve_recipe_prompt_message = TextMessage(frm="ai",
                                                content=TextContent(text="Would you like to improve the recipe?"))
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

