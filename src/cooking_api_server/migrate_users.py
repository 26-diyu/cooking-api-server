"""One-time migration: hash plaintext passwords and make usernames unique.

Shows what would change by default. Stop the server and pass --apply to change the database.
"""
import argparse

from sqlmodel import Session, select

from cooking_api_server.passwords import hash_password, is_hashed
from cooking_api_server.relational_database import Users, create_database_engine, usernames_are_unique


def migrate(engine, apply: bool) -> None:
    with Session(engine) as session:
        seen = set()
        duplicates, plaintext = [], []
        for user in session.exec(select(Users).order_by(Users.id)).all():
            if user.username in seen:
                duplicates.append(user)
                continue
            seen.add(user.username)
            if not is_hashed(user.password):
                plaintext.append(user)
        add_index = not usernames_are_unique(session.connection())

        # Logins were checked against the first account, so later ones are the unused ones.
        # Conversations belong to the username and are not affected.
        for user in duplicates:
            print(f"Duplicate account to delete: id={user.id} username={user.username!r}")
        print(f"Duplicate accounts to delete: {len(duplicates)}")
        print(f"Plaintext passwords to hash: {len(plaintext)}")
        print(f"Unique index on usernames to add: {'yes' if add_index else 'no'}")
        if not apply:
            print("Nothing was changed. Run again with --apply to make these changes.")
            return

        for user in duplicates:
            session.delete(user)
        for user in plaintext:
            user.password = hash_password(user.password)
            session.add(user)
        session.flush()
        if add_index:
            session.connection().exec_driver_sql("CREATE UNIQUE INDEX users_username_key ON users (username)")
        session.commit()
        print("Done.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="change the database")
    migrate(create_database_engine(echo=False), parser.parse_args().apply)
