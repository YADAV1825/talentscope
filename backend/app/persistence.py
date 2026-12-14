"""One small service, one writer. An advisory lease guards single-worker admission.

Run projections are bounded by retention and the global daily limit. At larger scale
replace the in-process index and lock with transactional claims and a worker queue.
"""

import logging
import threading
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
        self.lease_acquired = db is None
        self.lease_failed = False
        self.on_lease = None
        self._closing = False
        if db:
            self.try_lease()

    def _load(self):
        self.records = {}
        for row in self.db.execute("SELECT snapshot FROM talent.runs"):
            record = Record.model_validate(row["snapshot"])
            self.records[record.id] = record

    def try_lease(self) -> bool:
        """Acquire the single-writer advisory lock and load committed run snapshots."""
        with self.lock:
            if self.lease_acquired:
                return True
            if not self.db:
                self.lease_acquired = True
                return True
            row = self.db.execute("SELECT pg_try_advisory_lock(884314108) AS acquired").fetchone()
            if not row or not row["acquired"]:
                return False
            self._load()
            self.lease_acquired = True
            self.lease_failed = False
            if self.on_lease:
                self.on_lease()
            logging.info('{"event": "lease_acquired"}')
            return True

    def require_lease(self, timeout=25):
        """Wait out a draining predecessor during zero-downtime rolling deploys, else fail closed."""
        with self.lock:
            if self.lease_acquired:
                return
            deadline = time.monotonic() + timeout
            while not self._closing and not self.try_lease():
                if time.monotonic() >= deadline:
                    self.lease_failed = True
                    raise RuntimeError("Run only one TalentScope process per database")
                time.sleep(0.25)
            if self._closing and not self.lease_acquired:
                raise RuntimeError("Service is shutting down.")

    def start_handoff_watcher(self, timeout=30):
        """Claim the lease in background once Railway sends SIGTERM to the previous replica."""
        if self.lease_acquired or not self.db:
            return

        def watch():
            try:
                self.require_lease(timeout=timeout)
            except Exception:
                self.lease_failed = True
                logging.error('{"event": "lease_handoff_failed"}')

        threading.Thread(target=watch, name="lease-handoff", daemon=True).start()

    def stop(self):
        self._closing = True

    def save(self, run):
        """Publish only after durability. UI reads never observe a half-updated pause."""
        with self.lock:
            self.require_lease()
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
        with self.lock:
            self.require_lease()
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
        pool.wait(timeout=15)
        saver = PostgresSaver(pool, serde=serde)
        store = PostgresStore(pool)
        # Skip repeated DDL setup locks on warm rolling restarts once tables already exist.
        schema_row = db.execute(
            "SELECT to_regclass('talent_graph.checkpoints') AS c, to_regclass('talent_graph.store') AS s"
        ).fetchone()
        if not schema_row or not schema_row["c"]:
            saver.setup()
        if not schema_row or not schema_row["s"]:
            store.setup()
        repo = Repository(db)
        try:
            yield repo, saver, store
        finally:
            repo.stop()
