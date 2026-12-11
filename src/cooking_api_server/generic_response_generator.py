from cooking_api_server.data_model import Messages, TextContent, TextMessage
from cooking_api_server.relational_database import RelationalDatabase, RecipeConversation


class GenericResponseGenerator:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()

    def generate_response(self, username: str, recipe_conversation_id: str, messages:list) -> RecipeConversation:
        response_payload = []
        ingredient_message = TextMessage(frm="ai", content=TextContent(text="Generic Response"))
        response_payload.append(ingredient_message)
        recipe_conversation_id = self.relational_database.add_recipe_conversation(username,
                                                                                  recipe_conversation_id,
                                                                                  response_payload)
        recipe_conversation_title = self.relational_database.get_recipe_conversation_title(username,
                                                                                           recipe_conversation_id)
        print("recipe_conversation_id:", recipe_conversation_id)
        recipe_conversation = RecipeConversation(id=recipe_conversation_id, title=recipe_conversation_title, messages=response_payload)
        return recipe_conversation
