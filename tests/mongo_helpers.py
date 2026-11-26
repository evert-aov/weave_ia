"""Adaptador asíncrono de mongomock para probar consultas sin un servidor Mongo externo."""

import mongomock

from app.history import ChatHistoryStore


class AsyncMockCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def sort(self, *args, **kwargs):
        self.cursor = self.cursor.sort(*args, **kwargs)
        return self

    def limit(self, value):
        self.cursor = self.cursor.limit(value)
        return self

    async def to_list(self, length=None):
        result = list(self.cursor)
        return result if length is None else result[:length]


class AsyncMockCollection:
    def __init__(self, collection):
        self.collection = collection

    async def create_index(self, *args, **kwargs):
        return self.collection.create_index(*args, **kwargs)

    async def update_one(self, *args, **kwargs):
        return self.collection.update_one(*args, **kwargs)

    async def find_one_and_update(self, *args, **kwargs):
        return self.collection.find_one_and_update(*args, **kwargs)

    async def find_one(self, *args, **kwargs):
        return self.collection.find_one(*args, **kwargs)

    async def insert_one(self, *args, **kwargs):
        return self.collection.insert_one(*args, **kwargs)

    async def delete_many(self, *args, **kwargs):
        return self.collection.delete_many(*args, **kwargs)

    def find(self, *args, **kwargs):
        return AsyncMockCursor(self.collection.find(*args, **kwargs))


class AsyncMockDatabase:
    def __init__(self):
        self.database = mongomock.MongoClient()["weave_test"]

    def __getitem__(self, name):
        return AsyncMockCollection(self.database[name])


def make_test_store(database=None):
    return ChatHistoryStore(database if database is not None else AsyncMockDatabase())
