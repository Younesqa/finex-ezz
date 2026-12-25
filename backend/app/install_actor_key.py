"""Give the database the key for the actor proofs of the API (app/core/db_actor.py).

Run once after migration f2b8d4c6e913 and again whenever SECRET_KEY changes, from the
backend directory, with DATABASE_URL naming the owner of the database and SECRET_KEY the
one of the API:

    python -m app.install_actor_key
"""

from app.core.db_actor import install_actor_key
from app.db.session import engine


if __name__ == "__main__":
    with engine.begin() as connection:
        install_actor_key(connection)
    print(f"Actor key installed in {engine.url.host}/{engine.url.database}")
