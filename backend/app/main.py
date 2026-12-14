"""Composition root. Public probes are intentionally separate from owner-only routes."""

import json
import logging
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool

from app.agent.graph import build_graph
from app.agent.model import Analyst
from app.api import Event, Resume, Run, Start
from app.auth import Identity
from app.config import Settings
from app.persistence import persistence
from app.runner import Runner
from app.schemas import Evidence, MarketBrief
from app.tools import make_tool


def create_app(settings=None, *, analyst=None, search=None):
    """Tests may inject doubles. No environment switch can serve synthetic reports."""
    settings = settings or Settings()
    identity = Identity(settings)
    Owner = Annotated[str, Depends(identity)]
    for name in ("httpx", "httpcore", "openai", "psycopg.pool"):
        logging.getLogger(name).setLevel(logging.CRITICAL)

    @asynccontextmanager
    async def lifespan(app):
        with persistence(settings) as (repo, saver, store), httpx.Client() as client:
            # A checkpointed report remains readable if a local operator removes a key.
            model = analyst or (Analyst(settings) if settings.configured else None)
            graph = build_graph(model, search or make_tool(settings, client), saver, store)
            runner = Runner(repo, graph, settings, enabled=model is not None)

            def initialize():
                if repo.db is not None:
                    # The libraries track migration versions. Table existence alone
                    # misses partial setup and upgrades. Only the lease holder runs DDL.
                    saver.setup()
                    store.setup()
                repo.prune(saver, settings.expiry_days)
                runner.recover()

            repo.start(initialize)
            app.state.runner = runner
            try:
                yield
            finally:
                # Finish in-flight checkpoint writes within Railway's SIGTERM grace period before releasing the lease.
                await run_in_threadpool(app.state.runner.shutdown)

    app = FastAPI(title="TalentScope", version="1.0", lifespan=lifespan)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        except Exception as exc:
            logging.error(json.dumps({"event": "http_error", "type": type(exc).__name__}))
            return JSONResponse(
                {"detail": "Service temporarily unavailable."},
                503,
                headers={"Cache-Control": "no-store"},
            )

    # Wrap even guard-generated 503s so the Vercel client can read their JSON.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-Guest-Token"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Check the submitted fields and try again."}, 422)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/ready")
    def ready():
        # Cutover probe, deliberately not an admission guarantee. During Railway
        # replacement the predecessor may still own the lease for a few seconds.
        runner = app.state.runner
        if not runner.enabled or runner.repo.lease_failed:
            raise HTTPException(503, "Service is not ready.")
        if runner.repo.db:
            runner.repo.db.execute("SELECT 1")
        return {"ready": True}

    @app.post("/api/runs", status_code=202)
    def start(body: Start, owner: Owner) -> Run:
        return app.state.runner.start(body, owner)

    @app.get("/api/history")
    def history(owner: Owner) -> list[Run]:
        return app.state.runner.history(owner)

    @app.get("/api/runs/{key}")
    def status(key: UUID, owner: Owner) -> Run:
        return app.state.runner.owned(key, owner).public()

    @app.post("/api/runs/{key}/resume", status_code=202)
    def resume(key: UUID, body: Resume, owner: Owner) -> Run:
        return app.state.runner.resume(key, body, owner)

    @app.get("/api/runs/{key}/events")
    def events(key: UUID, owner: Owner) -> list[Event]:
        return status(key, owner).events

    @app.get("/api/runs/{key}/brief")
    def brief(key: UUID, owner: Owner) -> MarketBrief:
        return app.state.runner.result(key, owner)["brief"]

    @app.get("/api/runs/{key}/evidence")
    def evidence(key: UUID, owner: Owner) -> Evidence:
        return brief(key, owner).evidence

    @app.get("/api/runs/{key}/brief/markdown", response_class=PlainTextResponse)
    def markdown(key: UUID, owner: Owner):
        return PlainTextResponse(
            app.state.runner.result(key, owner)["markdown"],
            media_type="text/markdown",
            headers={"Content-Disposition": 'attachment; filename="brief.md"'},
        )

    return app


app = create_app()
