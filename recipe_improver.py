from enum import Enum

from data_model import MessageItem, RecipeContent, TextMessage, TextContent, RecipeMessage
from relational_database import RecipeConversation, RelationalDatabase

from cooking.ml.cooking_image_classifier import CookingImageClassifier

class ImageTypeEnum(str, Enum):
    CLOSE_UP = "close_up"
    FAR_OFF = "far_off"

class RecipeImprover:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()
        self.cooking_image_classifier = CookingImageClassifier()

    def classify_image(self, image_path):
        prediction_class = self.cooking_image_classifier.classify(image_path)
        if prediction_class == 0:
            return ImageTypeEnum.CLOSE_UP
        else:
            return ImageTypeEnum.FAR_OFF

    def improve_recipe(self, username, recipe_conversation_id, messages) -> RecipeConversation:
        response_messages = []
        original_recipe_message = None
        for i in range(len(messages)-1, -1, -1):
            message = messages[i]
            print("i:, message:", i, message)
            if message["mtype"] == 'recipe':
                original_recipe_message = message
                break

        if original_recipe_message is None:
            new_message = TextMessage(frm="ai", content=TextContent(text="No generated recipe found in the past messages"))
            response_messages.append(new_message)
            self.relational_database.add_recipe_conversation(username, response_messages)
            recipe_conversation = RecipeConversation(id=recipe_conversation_id, messages=response_messages)
            return recipe_conversation
        original_recipe_content = original_recipe_message["content"]
        print("original_recipe_content:", original_recipe_content)
        improved_recipe_content = RecipeContent(description="Here is the improved recipe")
        for step in original_recipe_content["steps"]:
            image_type = self.classify_image(step["image_path"])
            print("image_path:", step["image_path"])
            print("image_type:", image_type)
            if image_type is ImageTypeEnum.CLOSE_UP:
                improved_recipe_content.steps.append(step)
            else:
                print("Skipping the step :", step)
        improved_recipe_message = RecipeMessage(frm="ai", mtype='recipe', content=improved_recipe_content)
        print("improved_recipe_message:", improved_recipe_message)
        response_messages.append(improved_recipe_message)
        improve_recipe_prompt_message = TextMessage(frm="ai",
                                                    content=TextContent(text="Would you like to list the ingredients for the recipe?"))
        response_messages.append(improve_recipe_prompt_message)
        print("response_payload:", response_messages)
        recipe_conversation_id = self.relational_database.add_recipe_conversation(username,
                                                                                  recipe_conversation_id,
                                                                                  response_messages)
        print("recipe_conversation_id:", recipe_conversation_id)
        recipe_conversation = RecipeConversation(id=recipe_conversation_id,
                                                    messages=response_messages)
        return recipe_conversation
