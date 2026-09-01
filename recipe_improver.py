import requests
from enum import Enum

from data_model import RecipeContent, TextMessage, TextContent, RecipeMessage
from relational_database import RecipeConversation, RelationalDatabase

class ImageTypeEnum(str, Enum):
    CLOSE_UP = "close_up"
    FAR_OFF = "far_off"

class RecipeImprover:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()
        self.api_url = "http://127.0.0.1:8028/api/classify-image"

    def classify_image(self, image_path):
        payload = {"image_path": image_path}
        headers = {"Content-Type": "application/json"}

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
            if response_json["image_class"] == "close_up":
                return ImageTypeEnum.CLOSE_UP
            else:
                return ImageTypeEnum.FAR_OFF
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
        return ImageTypeEnum.CLOSE_UP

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
