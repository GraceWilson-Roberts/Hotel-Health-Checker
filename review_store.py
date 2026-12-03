from contextlib import closing
import sqlite3

from app_storage import data_directory
from checker import code_key, name_key


def confirmation_database():
    return data_directory() / "confirmations.sqlite3"


def read_confirmations(path):
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as db:
        return {
            (destination, h_code): listing
            for destination, h_code, listing in db.execute("SELECT destination, h_code, listing FROM confirmations")
        }


def save_confirmation(path, destination, h_code, listing):
    destination, h_code = name_key(destination), code_key(h_code)
    if not destination or not h_code:
        raise ValueError("A destination and H code are required.")

    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS confirmations (
                destination TEXT NOT NULL,
                h_code TEXT NOT NULL,
                listing TEXT NOT NULL,
                PRIMARY KEY (destination, h_code)
            )
        """)
        if listing:
            db.execute("""
                INSERT INTO confirmations (destination, h_code, listing)
                VALUES (?, ?, ?)
                ON CONFLICT (destination, h_code) DO UPDATE SET listing = excluded.listing
            """, (destination, h_code, listing))
        else:
            db.execute(
                "DELETE FROM confirmations WHERE destination = ? AND h_code = ?", (destination, h_code),
            )
