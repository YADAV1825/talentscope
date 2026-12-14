"""Execute background work without holding an HTTP connection through model calls."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from langgraph.types import Command

from app.api import Event, Pause, Record, Resume, Start
from app.tools import RunError

STAGES = {
    "intake_request": "Received hiring request",
    "assess_clarity": "Reviewed hiring scope",
    "generate_search_plan": "Prepared search plan",
    "decide_tool_calls": "Selected search terms",
    "execute_job_tools": "Collected unique postings",
    "analyse_batches": "Reviewed job descriptions",
    "assess_search_coverage": "Matched relevant postings",
    "broaden_search": "Expanded search",
    "calculate_market_metrics": "Calculated pay, skills and demand",
    "generate_structured_brief": "Prepared recommendations",
    "validate_and_render": "Checked supporting evidence",
}


def config(key):
    return {"configurable": {"thread_id": str(key)}, "max_concurrency": 3, "recursion_limit": 48}


class Runner:
    def __init__(self, repo, graph, settings, enabled=True):
        self.enabled = enabled
        self.repo, self.graph, self.settings = repo, graph, settings
        self.executor = ThreadPoolExecutor(max_workers=3)
        # Never blindly replay a paid call after process loss. Recover completed checkpoints
        # or published pauses; interrupt IDs make stale browser responses safe to reject.
        for r in list(repo.records.values()):
            if r.status in ("created", "running"):
                self.finish(r, recovery=True)

    def owned(self, key, owner):
        with self.repo.lock:
            r = self.repo.records.get(key)
            if not r or r.owner != owner:
                raise HTTPException(404, "Analysis not found.")
            if self.expired(r):
                raise HTTPException(410, "This analysis expired.")
            return r.model_copy(deep=True)

    def expired(self, r):
        return datetime.now(UTC) - r.created > timedelta(days=self.settings.expiry_days)

    def start(self, body: Start, owner):
        with self.repo.lock:
            now = datetime.now(UTC)
            records = list(self.repo.records.values())
            fingerprint = sha256(body.model_dump_json().encode()).hexdigest()
            for r in records:
                if (owner, body.request_id) == (r.owner, r.request_id):
                    if r.fingerprint != fingerprint:
                        raise HTTPException(409, "Request ID already used.")
                    return self.owned(r.id, owner).public()
            recent = [r for r in records if now - r.created < timedelta(days=1)]
            limit = (
                self.settings.guest_daily
                if owner.startswith("guest:")
                else self.settings.user_daily
            )
            if (
                len(recent) >= self.settings.global_daily
                or sum(r.owner == owner for r in recent) >= limit
                or sum(now - r.created < timedelta(minutes=1) for r in recent)
                >= self.settings.starts_per_minute
            ):
                raise HTTPException(429, "Analysis limit reached. Please try again later.")
            r = Record(
                id=uuid4(),
                owner=owner,
                created=now,
                request=body.request,
                request_id=body.request_id,
                fingerprint=fingerprint,
            )
            return self.submit(r, {"owner": owner, **body.model_dump(exclude={"request_id"})})

    def resume(self, key, body: Resume, owner):
        # Compare and consume under the same lock. Thread ID alone cannot distinguish
        # two successive clarification rounds or a double-click on the review form.
        with self.repo.lock:
            r = self.owned(key, owner)
            p = r.pause
            if not p or p.pause_id != body.pause_id:
                raise HTTPException(409, "This step has already been submitted.")
            if (
                p.kind == "clarification"
                and not body.plan
                and body.answers
                and len(body.answers) == len(p.questions)
            ):
                value = body.answers
            elif (
                p.kind == "approval"
                and body.plan
                and body.answers is None
                and body.plan.days <= p.max_days
            ):
                value = body.plan.model_dump()
            else:
                raise HTTPException(422, "Complete all fields within the search limits.")
            return self.submit(r, Command(resume=value))

    def submit(self, r, payload):
        if not self.enabled:
            raise HTTPException(503, "Analysis providers are not configured.")
        if sum(v.status == "running" for v in self.repo.records.values()) >= 6:
            raise HTTPException(503, "All analysis slots are occupied. Try again shortly.")
        r.status, r.pause = "running", None
        self.repo.save(r)
        response = r.public()
        self.executor.submit(self.execute, r, payload)
        return response

    def execute(self, r, payload):
        try:
            for update in self.graph.stream(
                payload, config(r.id), stream_mode="updates", durability="sync"
            ):
                for node, delta in update.items():
                    if node not in STAGES:
                        continue
                    if node == "analyse_batches" and r.events[-1].stage == STAGES[node]:
                        continue
                    count = None
                    if node == "execute_job_tools":
                        count = len(delta["jobs"])
                    elif node == "assess_search_coverage":
                        count = delta["attempts"][-1].relevant_total
                    r.events.append(Event(stage=STAGES[node], count=count))
                    self.repo.save(r)
            self.finish(r)
        except Exception as exc:
            # No exception text from a provider: HTTP errors can contain credentialed URLs.
            logging.error(
                json.dumps({"event": "run_failed", "run": str(r.id), "type": type(exc).__name__})
            )
            r.status = "failed"
            r.error = (
                str(exc)
                if isinstance(exc, RunError)
                else "Analysis stopped unexpectedly. Please retry."
            )
            self.repo.save(r)

    def finish(self, r, recovery=False):
        snapshot = self.graph.get_state(config(r.id)) if self.graph else None
        if snapshot and snapshot.interrupts:
            item = snapshot.interrupts[0]
            r.pause = Pause(pause_id=item.id, **item.value)
            r.status = "awaiting_" + r.pause.kind
        elif snapshot and not snapshot.next and snapshot.values.get("markdown"):
            r.status = "completed"
        else:
            r.status = "failed"
            r.error = (
                "Server restarted during analysis. Please retry."
                if recovery
                else "No validated report was produced."
            )
        self.repo.save(r)

    def result(self, key, owner):
        if self.owned(key, owner).status != "completed":
            raise HTTPException(409, "The brief is not ready.")
        return self.graph.get_state(config(key)).values
