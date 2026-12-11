import os
from unittest.mock import create_autospec, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

from cooking_api_server import relational_database
from cooking_api_server.relational_database import RelationalDatabase


@pytest.fixture(scope="session")
def main_module(tmp_path_factory):
    """Import the app without a running Postgres or Ollama.

    Importing main connects to the database and embeds the classifier's
    reference examples, so both are stubbed for the duration of the import.
    """
    settings = {
        "database_host": "localhost",
        "database_name": "test",
        "user_name": "test",
        "password": "test",
        "shared_path": str(tmp_path_factory.mktemp("shared")),
    }
    with (
        patch.dict(os.environ, settings),
        patch("cooking_api_server.relational_database.RelationalDatabase.get_instance"),
        patch("cooking_api_server.intent_classifier.HybridIntentClassifier.__init__", return_value=None),
    ):
        from cooking_api_server import main
    return main


@pytest.fixture
def client(main_module):
    return TestClient(main_module.app)


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    monkeypatch.setattr(relational_database, "create_database_engine", lambda: engine)
    return engine


@pytest.fixture
def user_client(engine, main_module, monkeypatch):
    database = RelationalDatabase()
    monkeypatch.setattr(main_module, "relational_database", database)
    monkeypatch.setattr(RelationalDatabase, "get_instance", lambda: database)
    return TestClient(main_module.app)


@pytest.fixture
def database(monkeypatch):
    # autospec also checks that methods are called with the right arguments
    database = create_autospec(RelationalDatabase, instance=True)
    database.get_transcript.return_value = None
    database.get_recipe_conversation_title.return_value = "Samosa"
    database.add_recipe_conversation.side_effect = lambda username, conversation_id, messages: conversation_id
    monkeypatch.setattr(RelationalDatabase, "get_instance", lambda: database)
    return database
