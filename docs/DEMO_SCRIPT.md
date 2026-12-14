# Record a 2:40 walkthrough

Production demo environment: <https://talentscope-three.vercel.app> (API readiness: <https://talentscope-api-production.up.railway.app/api/ready>).

Before recording, confirm `/api/ready` returns `{"ready":true}`, review both committed sample directories, and open the listed source files at the indicated symbols. Keep the editor large enough to read cleanly. Close any terminal displaying `.env` keys. Keep the completed Bangalore or Austin report open in a second browser tab as backup in case live provider latency spikes. Say clearly if you switch tabs.

**0:00–0:20 · `docs/GRAPH.md`, rendered Mermaid**

“TalentScope turns a hiring request into a market brief. These are the two decisions:
do I understand the hire, and did I find enough relevant ads? I classify the ads before
checking coverage because a page of unrelated results shouldn't count.”

**0:20–0:45 · Workspace, then `backend/app/agent/state.py`**

Enter `Engineer, Texas`, with plan review off. “This leaves the discipline and geography
open. The state keeps the original request, exchanges and search plan. Jobs and extracted
rows are keyed by posting ID. Only parallel workers share a reducer.”

**0:45–1:10 · `backend/app/agent/graph.py` → `clarify_user`; `backend/app/runner.py` → `resume`**

“The question comes from the earlier assessment. This node calls interrupt. I can reload
and answer on the same thread.” Reload; answer `Software Engineer` and `Austin`.
“The API checks ownership and the current pause ID. Command resumes the saved thread.
The pause node runs again, so it doesn't make paid calls.”

**1:10–1:35 · `backend/app/agent/model.py` → `decide`; `backend/app/tools.py` → `make_tool`**

“The model chooses a title through a bound search tool. I validate it against the plan
before querying our 109 verified public ATS employer boards (Greenhouse primary with fail-open Ashby, Lever and SmartRecruiters adapters). There are at most two expansions. Retrying a timeout is a separate operation, not another expansion.”

**1:35–2:00 · `backend/app/agent/routing.py` → `dispatch`, `coverage`; `backend/app/metrics.py` → `calculate`**

“Send fans out just the new ads. I merge by ID, count aliases once per ad and calculate
the quartiles on individual annual amounts. I never average batch medians or count
predictions as disclosed pay.”

**2:00–2:30 · `backend/app/brief.py` → `validate_evidence`, then completed report**

“The model selects supported recommendations. I can reconstruct the text and figures
from the choices and evidence. Here is one skill, its denominator and the actual ads.”
Open the strongest available evidence. Read a real number from the screen. If pay is
missing, explain the withheld band. “The outlook estimates advertising pressure, not
the number of candidates.” Show run notes and export.

**2:30–2:40 · `backend/tests/test_graph.py`**

“I test through 500 postings and partial batch loss. Next I'd compare these classifications
with recruiter labels.” Stop recording. Check audio and link permissions.

For the live interview, start the normal API and frontend, never `tests.ui_server`. Ask
the interviewer for any missing business detail rather than guessing a clarification answer.
