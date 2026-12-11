from unittest.mock import patch

import pytest


@pytest.fixture(scope="session")
def main_module():
    """Import the app without a running Postgres or Ollama.

    Importing main connects to the database and embeds the classifier's
    reference examples, so both are stubbed for the duration of the import.
    """
    with (
        patch("cooking_api_server.relational_database.RelationalDatabase.get_instance"),
        patch("cooking_api_server.intent_classifier.HybridIntentClassifier.__init__", return_value=None),
    ):
        from cooking_api_server import main
    return main


@pytest.fixture
def client(main_module):
    from fastapi.testclient import TestClient

    return TestClient(main_module.app)
