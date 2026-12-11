import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from cooking_api_server import relational_database
from cooking_api_server.migrate_users import migrate
from cooking_api_server.passwords import hash_password, is_hashed, verify_password
from cooking_api_server.relational_database import RelationalDatabase, Users

ALICE = {"username": "alice", "password": "secret1"}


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


def stored_users(engine):
    with Session(engine) as session:
        return [(u.id, u.username, u.password) for u in session.exec(select(Users).order_by(Users.id))]


def test_hash_and_verify():
    stored = hash_password("pässword")
    assert is_hashed(stored)
    assert stored != hash_password("pässword")  # salted
    assert verify_password("pässword", stored)
    assert not verify_password("password", stored)
    assert not verify_password("plain", "plain")


def test_sign_up_stores_a_hash_and_allows_login(user_client, engine, capsys):
    assert user_client.post("/api/create-user", json=ALICE).json()["status"] == "success"
    assert user_client.post("/api/create-session", json=ALICE).status_code == 200
    (_, _, stored), = stored_users(engine)
    assert is_hashed(stored)
    output = capsys.readouterr().out
    assert "secret1" not in output and stored not in output


def test_duplicate_username_is_rejected(user_client, engine):
    user_client.post("/api/create-user", json=ALICE)
    response = user_client.post("/api/create-user", json={**ALICE, "password": "other12"})
    assert response.json() == {"status": "failure", "message": "Username already exists"}
    assert len(stored_users(engine)) == 1
    assert user_client.post("/api/create-session", json={**ALICE, "password": "other12"}).status_code == 401


@pytest.mark.parametrize(
    "credentials",
    [{}, {"username": "guestabcd1234"}, {"username": "alice"}, {"username": "alice", "password": "wrong"}],
)
def test_login_needs_the_right_password(user_client, credentials):
    user_client.post("/api/create-user", json=ALICE)
    assert user_client.post("/api/create-session", json=credentials).status_code == 401


def test_migration(engine):
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR, password VARCHAR)")
        connection.exec_driver_sql(
            "INSERT INTO users VALUES (1, 'alice', 'secret1'), (2, 'alice', 'other12'), (3, 'bob', 'hunter2')"
        )
    before = stored_users(engine)
    with pytest.raises(RuntimeError, match="migrate_users"):
        RelationalDatabase()

    migrate(engine, apply=False)
    assert stored_users(engine) == before

    migrate(engine, apply=True)
    database = RelationalDatabase()
    assert [(i, name) for i, name, _ in stored_users(engine)] == [(1, "alice"), (3, "bob")]
    assert database.check_password("alice", "secret1")
    assert not database.check_password("alice", "other12")
    assert database.check_password("bob", "hunter2")
    assert not database.insert_user("bob", "another1")

    migrated = stored_users(engine)
    migrate(engine, apply=True)  # safe to repeat
    assert stored_users(engine) == migrated
