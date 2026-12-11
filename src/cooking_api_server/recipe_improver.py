import requests
from enum import Enum

from cooking_api_server.data_model import RecipeContent, TextMessage, TextContent, RecipeMessage, ImprovedRecipeMessage
from cooking_api_server.intent_classifier import SEND_LINK_PROMPT
from cooking_api_server.relational_database import RecipeConversation, RelationalDatabase

class ImageTypeEnum(str, Enum):
    CLOSE_UP = "close_up"
    FAR_OFF = "far_off"

class RecipeImprover:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()
        self.api_url = "http://127.0.0.1:8028/api/classify-image"

    def classify_images(self, image_paths):
        payload = {"image_paths": image_paths}
        headers = {"Content-Type": "application/json"}
        image_classes = {}
        try:
            response = requests.post(
                self.api_url, json=payload, headers=headers, timeout=10
            )

            # Explicit handling for 400 Bad Request
            if response.status_code == 400:
                print(f"[Error 400] Bad Request: {response.text}")
                return ImageTypeEnum.CLOSE_UP

            # Raise an exception for other HTTP errors (4xx, 5xx)
            response.raise_for_status()
            response_json = response.json()
            for image_resp in response_json["images"]:
                image_classes[image_resp["image_path"]] = image_resp["image_class"]
        except requests.exceptions.HTTPError as http_err:
            print(
                f"[HTTP Error] Status Code {response.status_code}: {http_err}"
            )
        except requests.exceptions.ConnectionError:
            print("[Error] Failed to connect to the server. Is it running?")
        except requests.exceptions.Timeout:
            print("[Error] Request timed out.")
        except requests.exceptions.RequestException as err:
            print(f"[Error] An unexpected error occurred: {err}")
        return image_classes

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
            response_messages.append(TextMessage(frm="ai", content=TextContent(text=SEND_LINK_PROMPT)))
            self.relational_database.add_recipe_conversation(username, recipe_conversation_id, response_messages)
            recipe_conversation = RecipeConversation(id=recipe_conversation_id, messages=response_messages)
            return recipe_conversation
        original_recipe_content = original_recipe_message["content"]
        print("original_recipe_content:", original_recipe_content)
        improved_recipe_content = RecipeContent(description="Here is the improved recipe")
        image_paths = []
        for step in original_recipe_content["steps"]:
            image_paths.append(step["image_path"])
        image_classes = self.classify_images(image_paths)

        for step in original_recipe_content["steps"]:
            step_copy = step.copy()
            image_class = image_classes.get(step["image_path"], "non_recipe")
            print("image_path:", step["image_path"])
            print("image_class:", image_class)
            if image_class == "recipe":
                improved_recipe_content.steps.append(step_copy)
            else:
                print("Updating the image_status for the step_copy :", step_copy)
                step_copy["image_status"] = "to-be-replaced"
                print("Updated the image_status for the step_copy :", step_copy)
                improved_recipe_content.steps.append(step_copy)

        improved_recipe_message = ImprovedRecipeMessage(frm="ai", mtype='improved-recipe', content=improved_recipe_content)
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
        recipe_title = self.relational_database.get_recipe_conversation_title(username, recipe_conversation_id)
        recipe_conversation = RecipeConversation(id=recipe_conversation_id,
                                                    messages=response_messages, title=recipe_title)
        return recipe_conversation
