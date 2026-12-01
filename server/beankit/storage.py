"""Small SQLite stores. Writes finish before callers acknowledge ownership."""
import asyncio
import fcntl
import json
import os
import sqlite3
from pathlib import Path


class Database:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.ownership = (path.parent / (path.name + ".lock")).open("a")
        os.chmod(self.ownership.name, 0o600)
        try:
            fcntl.flock(self.ownership, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.ownership.close()
            raise RuntimeError("BeanKit requires one server process per database") from None
        self.connection = sqlite3.connect(path, check_same_thread=False)
        os.chmod(path, 0o600)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("CREATE TABLE IF NOT EXISTS stores (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.connection.commit()
        self.lock = asyncio.Lock()

    def store(self, name):
        return Store(self, name)

    async def save_many(self, values):
        rows = [(name, json.dumps(value, separators=(",", ":"), allow_nan=False)) for name, value in values.items()]
        def save():
            with self.connection:
                self.connection.executemany("INSERT OR REPLACE INTO stores VALUES (?,?)", rows)
        async with self.lock:
            task = asyncio.create_task(asyncio.to_thread(save))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise

    async def close(self):
        async with self.lock:
            await asyncio.to_thread(self.connection.close)
            self.ownership.close()


class Store:
    def __init__(self, database, name):
        self.database, self.name = database, name

    async def async_load(self):
        def load():
            row = self.database.connection.execute("SELECT value FROM stores WHERE name=?", (self.name,)).fetchone()
            return json.loads(row[0]) if row else None
        async with self.database.lock:
            return await asyncio.to_thread(load)

    async def async_save(self, value):
        raw = json.dumps(value, separators=(",", ":"), allow_nan=False)
        def save():
            with self.database.connection:
                self.database.connection.execute("INSERT OR REPLACE INTO stores VALUES (?,?)", (self.name, raw))
        async with self.database.lock:
            # A cancelled request must not release the SQLite lock mid-transaction.
            task = asyncio.create_task(asyncio.to_thread(save))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
