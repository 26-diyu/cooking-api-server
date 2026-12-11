import time

from cooking_api_server.relational_database import RelationalDatabase


class UserSession:
    def __init__(self):
        self.relational_database = RelationalDatabase.get_instance()

    def create(self, username, session_id, expiry=86400):
        if self.relational_database.create_user_session(username, session_id, expiry) is None:
            return False
        else:
            return True

    def is_valid(self, username, session_id):
        (created_at, expiry) = self.relational_database.get_user_session(username, session_id)
        if created_at is None or expiry is None or created_at + expiry <= time.time():
            return False
        return True

    def authenticate(self, username, password):
        if self.relational_database.get_password(username) == password:
            return True
        else:
            return False