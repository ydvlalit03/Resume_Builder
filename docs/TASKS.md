# Build plan: tasks

Companion to [HLD.md](HLD.md). Work top to bottom. Each task is small enough for 1–3 sessions and ends with something you can run or test.

**How to do every task (the loop):**
1. Read the HLD section linked in the task.
2. Write down the API contract or function signature first (request, response, errors).
3. Write the test first, or at least alongside the code.
4. Build it. Run it. Hit it with `curl` / HTTPie / Swagger UI (`/docs`).
5. Commit with a clear message. Tick the box.

Legend: 🎯 = what you will learn · ✅ = done when

---

## M0 — Project setup (½ week)

- [x] **T0.1 Repo layout + tooling**
  Create `backend/`, `compiler/`, `web/`, `docs/`. Python with `uv`, ruff (lint + format), mypy, pytest. Pre-commit hooks. `.gitignore`, `.env.example`.
  🎯 Python project structure, dependency management, why linters and type checkers matter.
  ✅ `uv run pytest` passes with one dummy test. `pre-commit run --all-files` is clean.

- [x] **T0.2 Docker Compose with Postgres**
  `docker-compose.yml` with a `db` service (named volume, healthcheck).
  🎯 Containers, volumes, networks, healthchecks.
  ✅ `docker compose up db` and `psql` can connect.

- [x] **T0.3 FastAPI skeleton + `GET /api/v1/health`**
  App factory, `config.py` with pydantic-settings, health route that checks the DB. Request-id middleware, structured JSON logging.
  🎯 ASGI, routing, dependency injection, middleware, 12-factor config.
  ✅ `curl /api/v1/health` → `{"status":"ok","db":"ok"}` and each log line has a `request_id`.

- [x] **T0.4 CI**
  GitHub Actions: ruff, mypy, pytest (with a Postgres service container).
  🎯 CI pipelines and why "works on my machine" is not enough.
  ✅ A green check on a pushed commit.

---

## M1 — Backend foundations: data → LaTeX → PDF (weeks 1–2)

- [x] **T1.1 Resume schema (Pydantic)** — HLD §5.1
  All sections, stable ids, `grade` tagged union, `layout`. Export the JSON Schema. Create fixtures: `lalit.json` (your real data) and `nasty.json` (special characters everywhere).
  🎯 Data modelling, validation, discriminated unions, why ids beat array indexes.
  ✅ Unit tests: valid fixture parses, and bad inputs (CGPA 11/10, missing name, bad URL) give clear errors.

- [x] **T1.2 Database layer** — HLD §5.2
  SQLAlchemy 2.0 models for `resumes`, Alembic migration, a repository class (`create`, `get`, `list`, `update_data(id, expected_version, data)`, `soft_delete`).
  🎯 ORM vs SQL, migrations, JSONB, the repository pattern, **optimistic locking** (`UPDATE … WHERE version = ?`).
  ✅ Integration tests against real Postgres, including the stale-version case returning "0 rows updated".

- [x] **T1.3 Resume CRUD APIs** — HLD §6.1
  `POST /resumes`, `GET /resumes`, `GET /resumes/{id}`, `PUT /resumes/{id}/data`, `PATCH /resumes/{id}`, `DELETE /resumes/{id}`. One error format for 404 / 409 / 422.
  🎯 REST semantics (PUT vs PATCH, 201 + Location, 204, 409), status codes, request/response models, OpenAPI docs.
  ✅ API tests for every endpoint and every error. Swagger `/docs` shows clean schemas.

- [x] **T1.4 LaTeX escaping** — HLD §7.2
  `latex_escape(s)` (single-pass regex) and `latex_url(s)`. Pure functions in `domain/`.
  🎯 Injection attacks (same idea as SQL injection and XSS), why chained `.replace()` is buggy, property-based testing with Hypothesis.
  ✅ Nasty-strings tests pass, and a Hypothesis test confirms no output contains an unescaped special character.

- [x] **T1.5 Template engine + first ATS template** — HLD §7.2, §8
  Jinja2 env with `((( )))` delimiters and `finalize=latex_escape`. Template registry reading `meta.yaml`. Adapt Jake's Resume (check licence) into `jake_ats/template.tex.j2`. Endpoints: `GET /templates`, `GET /resumes/{id}/tex`.
  🎯 Templating engines, separation of data and presentation, safe-by-default design.
  ✅ `GET /resumes/{id}/tex` for `lalit.json` returns valid LaTeX, and compiling it by hand in Overleaf works.
  Verified in the M1 audit: template 1.4.0 compiles with pdfLaTeX on TeX Live 2026 (Overleaf's engine), 1 page, Type 1 fonts with ToUnicode.

- [x] **T1.6 Compiler service** — HLD §8
  `compiler/Dockerfile` with Tectonic, pre-warm the bundle at build time. Tiny HTTP server: `POST /compile {tex}` → PDF + `X-Page-Count`, 422 with log, 504 on timeout. Non-root, read-only FS, no network, memory/CPU/pids limits, `--untrusted` (Tectonic 0.15 flag), kill the process group on timeout.
  🎯 Sandboxing, defence in depth, subprocess handling, timeouts, Docker security flags.
  ✅ Compiles `lalit.json`'s tex. Attack tests fail safely: `\write18{...}`, `\input{/etc/passwd}`, an infinite loop (`\def\x{\x}\x`) is killed at 10 s, and a huge loop does not OOM the host.

- [x] **T1.7 Verify ATS text extraction (spike, ½ day)** — HLD §8, §13.2
  Run `pdftotext` on the Tectonic PDF. Check ligatures (fi, ff), bullets, and special characters come out right. Upload to 2–3 free ATS checkers.
  🎯 How PDFs store text, why ATS parsers fail, making a decision from evidence.
  ✅ A short note in `docs/decisions/001-tex-engine.md`: Tectonic or pdfLaTeX, and why.

- [x] **T1.8 Compile API + cache** — HLD §6.2, §7.1
  `POST /resumes/{id}/compile` (render → hash → cache → compiler → page count via `pypdf`), `GET /pdfs/{pdf_id}` with immutable cache headers. Log `compile_ms` and `cached`.
  🎯 Content-addressed caching, HTTP caching headers, service-to-service calls (httpx, timeouts, retries), measuring latency.
  ✅ First compile < 3 s, second identical compile < 50 ms (cache hit). Logs show both.

- [x] **T1.9 Export endpoint** — HLD §6.2
  `GET /resumes/{id}/export`, filename `Name_Role_Resume.pdf` (sanitise: spaces → `_`, strip unsafe characters). Write a `pdf_exported` metric event.
  🎯 `Content-Disposition`, filename sanitisation.
  ✅ Browser downloads `Lalit_ML_Engineer_Resume.pdf` and its text is selectable.

**🚩 Gate M1: your own resume exports as one page from the API alone (no UI yet).**
✅ Passed 2026-10-25: a real resume exported via `GET /resumes/{id}/export` as a 1-page A4 PDF with selectable text (checked with `pdftotext`), and a `pdf_exported` event was recorded.

---

## M2 — Frontend foundations (week 2, overlaps M1)

- [x] **T2.1 Next.js setup + typed API client**
  Next.js (App Router, TS), Tailwind, shadcn/ui, TanStack Query. Generate types with `openapi-typescript` from `/openapi.json`. Add to CI.
  🎯 React fundamentals, server vs client components, contract-first frontend/backend integration.
  ✅ A page lists resumes from the real API with full type safety.
  As built: `backend/scripts/export_openapi.py` writes `web/openapi.json` (a backend test fails if it is stale), and `pnpm gen:api` turns that into `web/src/lib/api/schema.d.ts` (CI fails if it is stale). Next rewrites `/api/*` to FastAPI, so the browser stays same-origin and needs no CORS, as behind Caddy in production.

- [x] **T2.2 Resume list page (`/`)**
  List, create, delete.
  🎯 Queries vs mutations, cache invalidation, loading and error states.
  ✅ Create and delete work without a page reload.
  As built: `web/e2e/resume-list.spec.ts` (Playwright, against the real stack) proves it: it sets a `window` marker, creates and deletes a resume, and checks the marker survived.

- [x] **T2.3 Editor: section-tab forms + autosave (F1)** — HLD §9
  Tabs for every section. Add, remove, and reorder list items. Autosave with a 1 s debounce, send `version`, handle 409.
  🎯 Controlled forms, `useFieldArray`, debouncing, optimistic UI, conflict handling.
  ✅ Type, wait 1 s, reload the page, and the data is still there. Two tabs editing → the second gets a clear 409 message.
  As built: the backend stays the only validator. The form keeps every input as text (`web/src/lib/resume-form.ts`), and a 422's `errors[].loc` is mapped back onto the field, with a count per tab and a "Not saved" status. Only one PUT is in flight at a time, so a slow save is never overtaken. Pending edits are flushed when the route hides. Covered by `web/e2e/editor-autosave.spec.ts`: reload, two-tab 409, 422 on a field, and add/reorder.

- [x] **T2.4 Live PDF preview (F2)** — HLD §7.1
  Split view, `react-pdf`, compile 2 s after the last save, Refresh button, drop out-of-order responses, show compile errors nicely.
  🎯 Race conditions in UIs, `AbortController`, rendering PDFs in the browser.
  ✅ Typing fast never shows an older PDF after a newer one.
  As built: each compile takes a sequence number, and only the newest may update state (the previous request is also aborted). PDFs swap inside `startTransition`, so the old one stays visible until the new one has rendered. `web/e2e/preview.spec.ts` holds the first compile response back for 4 s and checks the newer PDF stays. With the sequence check and abort removed, that test fails. Errors show the TeX log, and an over-one-page result lists the longest bullets.

- [x] **T2.5 Template picker with ATS badge (F3)**
  Grid from `GET /templates`, badge Safe / Not optimised, switching calls `PATCH`.
  ✅ Switching templates re-renders the same data with no re-entry.
  As built: a switch PATCHes only `template_id` (which does not bump the data `version`, so autosave is unaffected), recompiles at once, and updates the bullet char limit. Only `jake_ats` exists until T4.3, so `web/e2e/template-picker.spec.ts` adds a mocked second template to prove the flow. Re-check against real templates in T4.3.

- [x] **T2.6 Export button (F5)**
  ✅ Downloads the correctly named PDF.
  As built: Export first awaits any pending or in-flight save, so the file matches the screen. It then fetches `/export` rather than navigating, so a failed compile shows a toast. The filename comes from `Content-Disposition`, with `filename*` (UTF-8) preferred. `web/e2e/export.spec.ts` checks the name `Lalit_Yadav_ML_Engineer_Resume.pdf`, one page, text extracted with pdf.js, an edit exported before autosave fired, and a 504.

---

## M3 — AI bullets (weeks 3–4)

- [x] **T3.1 LLM adapter** — HLD §7.3
  `LLMClient` interface, `GroqClient` (strict structured JSON output, timeout, retry with backoff), `FakeLLMClient` for tests. Log latency and tokens.
  🎯 Ports and adapters, dependency inversion, testing code that calls paid APIs without paying.
  ✅ Unit tests use the fake. One manual smoke test hits the real model (Groq).
  ⏳ Smoke test pending a `GROQ_API_KEY`: `uv run python -m scripts.llm_smoke`.

- [x] **T3.2 Fact checker** — HLD §7.3
  Pure function `check(output_bullets, input_text) -> (fixed_bullets, violations)`. Number extraction + `[X%]` replacement. Tech lexicon with aliases.
  🎯 Writing deterministic guards around non-deterministic systems, regex, normalisation, golden tests.
  ✅ 30+ unit tests covering invented numbers, invented tech, aliases (`postgres` vs `PostgreSQL`), and numbers that are in the input (must be kept).

- [x] **T3.3 `POST /ai/bullets` from free text**
  Prompt (in a versioned file), JSON schema, validate (exactly 3, ≤ `max_bullet_chars`, starts with a verb), fact-check, store in `ai_generations`, return placeholder spans.
  🎯 Prompt engineering, structured outputs, validation and retry.
  ✅ Input "Built a RAG chatbot for sports queries using LangChain and Pathway" → 3 bullets, no numbers except `[X%]`, only LangChain/Pathway/RAG as tech.

- [x] **T3.4 GitHub context fetcher + `GET /github/context`**
  README (truncated), languages, top-level dirs, last 30 commits. Token auth, cache by HEAD sha, handle 404, private repos, and rate limits.
  🎯 Consuming third-party REST APIs, rate limits, caching, graceful errors.
  ✅ Works on 3 of your own repos and returns a clear error for a missing repo.

- [x] **T3.5 GitHub and Q&A input types**
  Extend `/ai/bullets` to `type: "github"` and `type: "qa"`.
  ✅ Bullets from a repo URL mention only tech present in the repo.

- [x] **T3.6 Per-bullet transforms**
  `POST /ai/bullets/transform` for regenerate / shorter / more_technical. Same fact check.
  ✅ "Shorter" always returns fewer characters.

- [x] **T3.7 Events + daily cap**
  `POST /ai/events`, a daily AI-call cap returning 429, and a small `GET /metrics/ai` (acceptance rate).
  🎯 Product metrics, rate limiting.
  ✅ Acceptance rate is computed from real events.

- [x] **T3.8 Frontend AI panel**
  Input-type switcher, show 3 bullets, highlight `[X%]`, accept / edit / regenerate / shorter / more technical, send events. Accepted bullets save through the normal `PUT`.
  ✅ Full flow works end to end, and Export warns if `[X%]` remains.

- [x] **T3.9 Eval set**
  15–20 real project descriptions + repos (yours and friends'). A script runs generation and reports fact-check violations and length failures. Rerun after each prompt change.
  🎯 Evaluating LLM features like tests, instead of judging by vibes.
  ⏳ 20 cases from your public repos in `backend/evals/bullets/cases.yaml`; add friends' projects. First real run pending a `GROQ_API_KEY`: `GITHUB_TOKEN=$(gh auth token) uv run python -m scripts.eval_bullets`.

**🚩 Gate M3: ≥ 70 % of AI bullets accepted with light or no edits.**

---

## M4 — Polish + dogfood (week 5)

- [x] **T4.1 Overflow check + Shorten with AI (F6)** — HLD §7.4
  ✅ An overflowing resume shows the banner with the 3 longest bullets, and the shorten loop brings it to 1 page.

- [x] **T4.2 Duplicate versions (F7)**
  `POST /resumes/{id}/duplicate` + UI. Log a `version_created` event.
  ✅ Duplicate "ML Engineer" → "Data Analyst", edit one, and the other is unchanged.

- [x] **T4.3 Second ATS template + campus template**
  Campus template may use photo and tables, labelled "Not optimised".
  ✅ All 3 templates render `lalit.json` and `nasty.json` without errors (add to CI).

- [ ] **T4.4 ATS checker run**
  Run each ATS-safe template through 2–3 checkers. Record results in `docs/ats-results.md`.
  ✅ All sections and contact fields extracted.

- [x] **T4.5 Section reorder & hide (F8, P2)**
  Uses `layout` in the data. Drag to reorder in the UI.

- [ ] **T4.6 Deploy to VPS**
  Compose with `web`, `api`, `compiler`, `db`, `caddy` (TLS + basic auth). Internal network for the compiler. Nightly `pg_dump`. A deploy script or GitHub Action.
  🎯 Reverse proxies, TLS, production config, backups, deploying safely.
  ✅ Reachable over HTTPS behind basic auth, and a restored backup works.
  ⏳ Stack, Caddy, backups, restore and `deploy/deploy.sh` done and checked locally (see `docs/deploy.md`). Needs a VPS and a domain to go live.

- [x] **T4.7 Time-to-tailored-resume metric**
  Query `version_created` → `pdf_exported` duration.
  ✅ A number you can compare against the < 15 min target.

**🚩 Gate M4 (MVP done): < 15 min per tailored resume, and you are applying with it for real.**

---

## M5 — Phase 2 (weeks 6–8) — HLD §10

- [x] **T5.1 JD skill extraction + `POST /match`** (explainable score)
- [x] **T5.2 `POST /tailor` + proposal storage** (edits with paths, fact-checked)
- [x] **T5.3 Diff review UI + `POST /tailor/{id}/apply`** (creates a new version)
- [x] **T5.4 `JobSource` interface + Greenhouse and Lever sources**
- [ ] **T5.5 Aggregator source (Adzuna or JSearch) + YC ranking** (Adzuna built and unit-tested; live check pending an Adzuna key)
- [x] **T5.6 Scheduled job fetch + `GET /jobs`**
- [x] **T5.7 Application tracker: tables, APIs, kanban board**
- [x] **T5.8 Response-rate metric**

**🚩 Gate M5: response rate higher than the week-1 baseline.**

**Pending (waiting on the user):**
- [ ] Adzuna live check: add `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` (free at developer.adzuna.com) to `backend/.env`, run `uv run python -m scripts.fetch_jobs --keyword engineer`, then tick T5.5. Confirm the free plan's daily and monthly limits on the Adzuna dashboard.

---

## Open questions to settle as you go
- [x] Tectonic vs pdfLaTeX (answered by T1.7: Tectonic, see docs/decisions/001-tex-engine.md)
- [ ] Which 2–3 ATS checkers to standardise on (T4.4)
- [x] Job sources with usable APIs for remote, freelance, and YC roles (before T5.4): Greenhouse and Lever public board APIs (no key; companies listed in backend/app/data/job_boards.yaml), plus Adzuna or JSearch on their free tiers in T5.5
- [ ] Open-source the repo? (Recommended: yes. It is a strong portfolio piece, and you'll already have clean docs and CI.)
