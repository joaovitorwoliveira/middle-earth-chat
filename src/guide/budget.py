import sqlite3
from pathlib import Path


class Budget:
    def __init__(self, path, max_reservations):
        if max_reservations < 1:
            raise ValueError("Budget must allow at least one reservation")
        self.path = Path(path)
        self.max_reservations = max_reservations
        with sqlite3.connect(self.path) as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS reservations (id INTEGER PRIMARY KEY)")

    def reserve(self):
        with sqlite3.connect(self.path, timeout=10, isolation_level=None) as connection:
            connection.execute("BEGIN IMMEDIATE")
            used = connection.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
            if used >= self.max_reservations:
                connection.rollback()
                return False
            connection.execute("INSERT INTO reservations DEFAULT VALUES")
            connection.commit()
            return True
