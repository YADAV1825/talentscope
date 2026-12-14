"""One small service, one writer. An advisory lease guards single-worker admission.

Run projections are bounded by retention and the global daily limit. At larger scale
replace the in-process index and lock with transactional claims and a worker queue.
"""

import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import RLock

import psycopg
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.store.memory import InMemoryStore
from langgraph.store.postgres import PostgresStore
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app import schemas
from app.api import Record


class Repository:
    def __init__(self, db=None):
        self.lock = RLock()
        self.db = db
        self.records = {}
        if db:
            for row in db.execute("SELECT snapshot FROM talent.runs"):
                record = Record.model_validate(row["snapshot"])
                self.records[record.id] = record

    def save(self, run):
        """Publish only after durability. UI reads never observe a half-updated pause."""
        with self.lock:
            if self.db:
                self.db.execute(
                    """INSERT INTO talent.runs(id,owner_key,request_id,created,snapshot)
                    VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot""",
                    (
                        run.id,
                        run.owner,
                        run.request_id,
                        run.created,
                        Jsonb(run.model_dump(mode="json")),
                    ),
                )
            self.records[run.id] = run.model_copy(deep=True)

    def prune(self, saver, days):
        """Remove expired threads on startup, including the retained job snippets."""
        cutoff = datetime.now(UTC) - timedelta(days=days)
        expired = [key for key, run in list(self.records.items()) if run.created < cutoff]
        for key in expired:
            saver.delete_thread(str(key))
        if self.db and expired:
            self.db.execute("DELETE FROM talent.runs WHERE id = ANY(%s)", (expired,))
        for key in expired:
            del self.records[key]


def checkpoint_serializer():
    # Only application schemas may be reconstructed as custom Python objects.
    return JsonPlusSerializer(
        allowed_msgpack_modules=[
            (schemas.__name__, name)
            for name, obj in vars(schemas).items()
            if isinstance(obj, type) and obj.__module__ == schemas.__name__
        ]
    )


@contextmanager
def persistence(settings):
    serde = checkpoint_serializer()
    if not settings.database_url:
        yield Repository(), InMemorySaver(serde=serde), InMemoryStore()
        return
    uri = settings.database_url.get_secret_value()
    kwargs = {
        "autocommit": True,
        "row_factory": dict_row,
        "prepare_threshold": None,
        "connect_timeout": 8,
        # Keep the session lease TCP socket alive across idle Supabase/proxy windows.
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }

    # Session pooling or a direct connection is essential for SET and advisory locks.
    def configure(conn):
        conn.execute("SET search_path TO talent_graph")

    with (
        psycopg.connect(uri, **kwargs) as db,
        ConnectionPool(
            uri, min_size=1, max_size=5, kwargs=kwargs, configure=configure, open=False
        ) as pool,
    ):
        # Briefly wait out a draining old container on Railway before rejecting startup.
        deadline = time.monotonic() + 15
        while not db.execute("SELECT pg_try_advisory_lock(884314108) AS acquired").fetchone()[
            "acquired"
        ]:
            if time.monotonic() >= deadline:
                raise RuntimeError("Run only one TalentScope process per database")
            time.sleep(0.5)
        pool.wait(timeout=15)
        saver = PostgresSaver(pool, serde=serde)
        store = PostgresStore(pool)
        saver.setup()
        store.setup()
        yield Repository(db), saver, store
