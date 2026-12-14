"""One small service, one writer. An advisory lease guards single-worker admission.

Expired projections are removed on startup, not by a continuous sweeper. At larger
scale replace the in-process index and lock with transactional claims and a queue.
"""

import logging
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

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
    def __init__(self, db=None, connect=None):
        self.lock = threading.RLock()
        self._handoff = threading.Condition(self.lock)
        self.db = db
        self._connect = connect
        self.records = {}
        self.lease_acquired = db is None
        self.lease_failed = False
        self._closing = False
        self._watcher = None

    def _load(self):
        self.records = {}
        for row in self.db.execute("SELECT snapshot FROM talent.runs"):
            record = Record.model_validate(row["snapshot"])
            self.records[record.id] = record

    def start(self, initialize, timeout=30):
        """Only one thread polls PostgreSQL. Railway won't drain the old instance
        until the new one answers its probe, so contention must not block startup.
        """

        def claim():
            with self._handoff:
                if self._closing:
                    return False
                if self.db is not None:
                    row = self.db.execute(
                        "SELECT pg_try_advisory_lock(884314108) AS acquired"
                    ).fetchone()
                    if not row["acquired"]:
                        return False
                # Initialization calls save/prune under this same reentrant lock.
                # Other requests cannot see the index until recovery succeeds.
                self.lease_acquired = True
                try:
                    if self.db is not None:
                        self._load()
                    initialize()
                except Exception:
                    self.lease_acquired = False
                    self.lease_failed = True
                    raise
                finally:
                    self._handoff.notify_all()
                return True

        if claim():
            return

        def watch():
            deadline = time.monotonic() + timeout
            try:
                while not self._closing:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Another writer still holds the lease")
                    if claim():
                        logging.info('{"event": "lease_acquired"}')
                        return
                    time.sleep(0.25)
            except Exception as exc:
                with self._handoff:
                    self.lease_failed = True
                    self._handoff.notify_all()
                logging.error('{"event": "lease_handoff_failed", "type": "%s"}', type(exc).__name__)

        self._watcher = threading.Thread(target=watch, name="lease-handoff", daemon=True)
        self._watcher.start()

    def _reacquire_lease(self):
        """Recover from a transient pooler recycle without losing single-writer exclusivity.

        Supavisor session-mode restarts (AdminShutdown) terminate long-lived client
        connections and release their PostgreSQL session advisory locks. Re-claiming
        lock 884314108 before permitting reads or writes heals transient disconnects
        while still failing closed if another writer acquired the lock.
        """
        if self._closing or not self.lease_acquired or self._connect is None:
            self.lease_failed = True
            self._handoff.notify_all()
            return False
        old = self.db
        self.db = None
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        for attempt, delay in enumerate((0.0, 0.25, 0.5)):
            if delay:
                time.sleep(delay)
            if self._closing:
                self.lease_failed = True
                self._handoff.notify_all()
                return False
            cand = None
            try:
                cand = self._connect()
                row = cand.execute("SELECT pg_try_advisory_lock(884314108) AS acquired").fetchone()
            except psycopg.Error as exc:
                logging.warning(
                    '{"event": "lease_reconnect_retry", "attempt": %d, "type": "%s"}',
                    attempt + 1,
                    type(exc).__name__,
                )
                if cand is not None:
                    try:
                        cand.close()
                    except Exception:
                        pass
                continue
            if not row or not row["acquired"]:
                try:
                    cand.close()
                except Exception:
                    pass
                self.lease_acquired = False
                self.lease_failed = True
                self._handoff.notify_all()
                logging.error('{"event": "lease_lost"}')
                return False
            self.db = cand
            self.lease_failed = False
            logging.warning('{"event": "lease_reacquired"}')
            return True
        self.lease_acquired = False
        self.lease_failed = True
        self._handoff.notify_all()
        logging.error('{"event": "lease_reconnect_failed"}')
        return False

    def require_lease(self, timeout=25):
        # Condition.wait_for releases the entire RLock while waiting. Sleeping
        # under it would serialize a fresh timeout for each queued HTTP request.
        with self._handoff:
            self._handoff.wait_for(
                lambda: self.lease_acquired or self.lease_failed or self._closing, timeout
            )
            if self.lease_acquired and not self._closing and self.db is not None and self.db.closed:
                self._reacquire_lease()
            if self._closing or self.lease_failed or not self.lease_acquired:
                raise RuntimeError("Writer lease unavailable")

    def stop(self):
        with self._handoff:
            self._closing = True
            self._handoff.notify_all()
        if self._watcher:
            self._watcher.join()

    def _execute(self, fn):
        with self.lock:
            self.require_lease()
            if not self.db:
                return
            try:
                fn(self.db)
            except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
                # Pooler resets can sever the writer socket mid-query; re-claim once before failing.
                if not self._reacquire_lease():
                    raise RuntimeError("Writer lease unavailable") from exc
                fn(self.db)

    def save(self, run):
        """Publish only after durability. UI reads never observe a half-updated pause."""
        with self.lock:
            self.require_lease()
            if self.db:
                # Only an in-flight resume needs the crash marker. Settled
                # snapshots must still parse on the previous image (extra=forbid).
                snapshot = run.model_dump(mode="json")
                if run.status != "running" or run.consumed_pause_id is None:
                    snapshot.pop("consumed_pause_id")
                self._execute(
                    lambda db: db.execute(
                        """INSERT INTO talent.runs(id,owner_key,request_id,created,snapshot)
                        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot""",
                        (
                            run.id,
                            run.owner,
                            run.request_id,
                            run.created,
                            Jsonb(snapshot),
                        ),
                    )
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
            if expired:
                self._execute(
                    lambda db: db.execute("DELETE FROM talent.runs WHERE id = ANY(%s)", (expired,))
                )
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

    def open_writer():
        return psycopg.connect(uri, **kwargs)

    # Check pooled sockets on borrow and recycle idle connections across Supavisor restarts.
    with ConnectionPool(
        uri,
        min_size=1,
        max_size=5,
        kwargs=kwargs,
        configure=configure,
        check=ConnectionPool.check_connection,
        max_idle=120,
        max_lifetime=600,
        open=False,
    ) as pool:
        pool.wait(timeout=15)
        saver = PostgresSaver(pool, serde=serde)
        store = PostgresStore(pool)
        repo = Repository(open_writer(), connect=open_writer)
        try:
            yield repo, saver, store
        finally:
            repo.stop()
            if repo.db is not None and not repo.db.closed:
                repo.db.close()
