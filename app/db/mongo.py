import os

from dotenv import load_dotenv
from mongoengine import connect
from mongoengine.connection import get_db


load_dotenv()


def connect_to_mongo():
    mongo_url = os.getenv("MONGO_URL")
    mongo_db = os.getenv("MONGO_DB")

    if not mongo_url:
        raise RuntimeError("MONGO_URL is not set")

    connect(
        db=mongo_db,
        host=mongo_url,
    )


def ping_mongo():
    db = get_db()
    return db.command("ping")
