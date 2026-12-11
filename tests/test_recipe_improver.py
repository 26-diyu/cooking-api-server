import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cooking_api_server.data_model import RecipeContent, RecipeMessage, RecipeStep
from cooking_api_server.recipe_improver import RecipeImprover

IMAGE = "data/abcdefghij1/key-frames/frame_at_1.0s.jpg"


@pytest.fixture
def improve(database):
    """Improve a recipe with an image classifier that gives the specified response."""
    servers = []

    def improve(status, body):
        class Classifier(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Classifier)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        improver = RecipeImprover(base_path="")
        improver.api_url = f"http://127.0.0.1:{server.server_port}/api/classify-image"
        recipe = RecipeMessage(content=RecipeContent(steps=[RecipeStep(image_path=IMAGE, image_status="extracted")]))
        conversation = improver.improve_recipe("alice", 7, [recipe.model_dump()])
        return conversation.messages[0].content.steps[0]["image_status"]

    yield improve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_good_image_is_kept(improve):
    assert improve(200, {"images": [{"image_path": IMAGE, "image_class": "recipe"}]}) == "extracted"


def test_other_image_is_replaced(improve):
    assert improve(200, {"images": [{"image_path": IMAGE, "image_class": "non_recipe"}]}) == "to-be-replaced"


@pytest.mark.parametrize("status", [400, 500])
def test_recipe_is_still_returned_when_the_classifier_fails(improve, status):
    assert improve(status, {"detail": "error"}) == "to-be-replaced"
