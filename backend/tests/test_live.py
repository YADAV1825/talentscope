"""Explicit opt-in only: this test uses billable provider requests."""

import os

import pytest

from app.config import Settings
from app.samples import live


@pytest.mark.live
@pytest.mark.skipif(os.getenv("RUN_LIVE") != "1", reason="Requires paid provider opt-in")
def test_live_clear():
    brief, markdown = live(Settings(), "clear-request")
    assert not brief.notes.exchanges
    assert brief.demand.relevant == len(brief.evidence.postings)
    assert brief.outlook.label in markdown
