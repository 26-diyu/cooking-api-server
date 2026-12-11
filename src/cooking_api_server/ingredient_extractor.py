from cooking_api_server.data_model import IngredientMessage, TextContent, TextMessage, IngredientContent
from cooking_api_server.intent_classifier import GENERATE_RECIPE_PROMPT, SEND_LINK_FOR_INGREDIENTS_PROMPT
from cooking_api_server.recipe_language_model import RecipeLLM
from cooking_api_server.relational_database import DEFAULT_TITLE, RelationalDatabase, RecipeConversation
from cooking_api_server.youtube_client import YouTubeError
from cooking_api_server.youtube_util import find_latest_video_url


class IngredientExtractor:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()
        self.recipe_llm = RecipeLLM()

    def extract_ingredients(self, username: str, recipe_conversation_id: int, messages:list) -> RecipeConversation:
        title = self.relational_database.get_recipe_conversation_title(username, recipe_conversation_id)
        video_url = find_latest_video_url(messages)
        if video_url is None:
            response_payload = self._texts("No valid YouTube URL found", SEND_LINK_FOR_INGREDIENTS_PROMPT)
        else:
            try:
                ingredients = self.recipe_llm.extract_ingredients(video_url)
            except YouTubeError as e:
                response_payload = self._texts(str(e), SEND_LINK_FOR_INGREDIENTS_PROMPT)
            else:
                response_payload = [IngredientMessage(frm="ai", content=IngredientContent(ingredients=ingredients))]
                if not self._has_recipe_for_latest_link(messages):
                    response_payload += self._texts(GENERATE_RECIPE_PROMPT)
                if title == DEFAULT_TITLE:
                    title = self.recipe_llm.generate_title(video_url) or title
                    self.relational_database.update_recipe_conversation_title(username, recipe_conversation_id, title)
        self.relational_database.add_recipe_conversation(username, recipe_conversation_id, response_payload)
        return RecipeConversation(id=recipe_conversation_id, title=title, messages=response_payload)

    def _texts(self, *texts) -> list:
        return [TextMessage(frm="ai", content=TextContent(text=text)) for text in texts]

    def _has_recipe_for_latest_link(self, messages: list) -> bool:
        for message in reversed(messages):
            if message["mtype"] == "recipe":
                return True
            if find_latest_video_url([message]) is not None:
                return False
        return False
