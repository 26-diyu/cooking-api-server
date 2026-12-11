from cooking_api_server.data_model import Messages, IngredientMessage, TextContent, TextMessage, IngredientContent
from cooking_api_server.intent_classifier import LIST_INGREDIENTS_PROMPT
from cooking_api_server.recipe_language_model import RecipeLLM
from cooking_api_server.relational_database import RelationalDatabase, RecipeConversation
from cooking_api_server.youtube_client import YouTubeError


class IngredientExtractor:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()
        self.recipe_llm = RecipeLLM()

    def extract_ingredients(self, username: str, recipe_conversation_id: str, messages:list) -> RecipeConversation:
        video_url = None
        for i in range(len(messages)-1, -1, -1):
            message = messages[i]
            if message["mtype"] == "text":
                words = message["content"]["text"].split()
                for word in words:
                    if word.find("youtu.be") != -1 or word.find("youtube.com") != -1:
                        video_url = word
                        break
            if video_url is not None:
                break  # use the most recent link

        response_payload = []
        try:
            ingredients = self.recipe_llm.extract_ingredients(video_url)
            response_payload.append(IngredientMessage(frm="ai", content=IngredientContent(ingredients=ingredients)))
        except YouTubeError as e:
            for text in (str(e), LIST_INGREDIENTS_PROMPT):
                response_payload.append(TextMessage(frm="ai", content=TextContent(text=text)))
        recipe_conversation_id = self.relational_database.add_recipe_conversation(username,
                                                                                  recipe_conversation_id,
                                                                                  response_payload)
        recipe_conversation_title = self.relational_database.get_recipe_conversation_title(username, recipe_conversation_id)
        print("recipe_conversation_id:", recipe_conversation_id)
        recipe_conversation = RecipeConversation(id=recipe_conversation_id, title=recipe_conversation_title, messages=response_payload)
        return recipe_conversation
