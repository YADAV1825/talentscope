# Submission Checklist

Checked items cover the previous deployment or local artifacts as noted. The final
candidate has its own outstanding release checks below.

## Privacy, Security & Repository Hygiene

- [x] Public GitHub repository accessible anonymously: `https://github.com/YADAV1825/talentscope`
- [x] Confidential assessment PDF absent from working tree and full `git log` history
- [x] No populated `.env` or known Token Harbor key found in tracked history. Environment variable names and templates are intentional.
- [x] Frontend `dist/` build scanned cleanly for backend secrets (`VITE_API_BASE`, `VITE_AUTH_MODE`, `VITE_CLERK_PUBLISHABLE_KEY` only)
- [x] Supabase `talent` and `talent_graph` tables hardened under dedicated `talent_app` role with RLS enabled and zero `anon`/`authenticated` exposure
- [x] GitHub Actions CI passes on `main` (`backend-checks`, `frontend-checks`, `backend-image`)

## Deployed Infrastructure & Integrations

- [x] Frontend deployed & publicly accessible without Vercel SSO wall: `https://talentscope-three.vercel.app`
- [x] Backend deployed & healthy: `https://talentscope-api-production.up.railway.app/api/health` and `/api/ready` (`200 OK`)
- [x] Frontend communicates with deployed Railway backend over HTTPS (`CORS_ORIGINS` exact origin lock; zero `localhost` references in production bundle)
- [x] Supabase PostgreSQL persists metadata (`talent.runs`), LangGraph checkpoints (`talent_graph.checkpoints`), and cross-run store (`talent_graph.store`)
- [x] Earlier Railway handoff reported by deployment operator. Availability during cutover is not guaranteed.
- [x] Clerk (`AUTH_MODE=both`) & Guest workspace both verified end-to-end (evaluators need no login)

## Assessment Deliverables & Quality Gates

- [x] Clear request (`Data Analyst, Bangalore`) completed via real DeepSeek V4.1 Flash + 109-board panel; saved under `samples/clear-request/`
- [x] Ambiguous request (`Engineer, Texas` → `Software Engineer`, `Austin, Texas, USA`) clarified via real `interrupt()`, resumed via `Command`, and saved under `samples/ambiguous-request/`
- [x] Both `request.json`, `conversation.json`, `brief.json`, `brief.md`, and `run-notes.json` generated and consistent
- [x] README updated with live URLs, verified screenshots (`docs/screenshots/`), accurate local setup, and honest limitations
- [x] Four-section `WRITEUP.md` updated for reviewed code and refreshed samples
- [x] Walkthrough `docs/DEMO_SCRIPT.md`, `docs/PRODUCTION_SETUP.md`, and `docs/QA_REPORT.md` finalized

## Before sending

- [ ] Gemini: follow the [release handoff](FINAL_TECHNICAL_REVIEW.md#release-handoff-for-gemini), verify the public commit, image digest, frontend build and authenticated/guest smoke checks.
- [ ] Candidate: record the 2–3 minute code walkthrough, review the write-up in your own words and open every shared link signed out.
- [ ] Candidate: submit the repository, write-up, recording and optional live link by the deadline.
