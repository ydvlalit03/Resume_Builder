# Fresher Resume Builder

A resume builder for Indian tech freshers. You fill in your data once and get one-page, ATS-safe LaTeX resumes. AI writes your project bullets, and later versions will tailor the resume to each job.

> **Status:** M1 (backend) and M2 (frontend) done. The web app lists resume versions, edits every section with autosave, shows a live PDF preview, switches templates and exports `Name_Role_Resume.pdf`. AI bullets are next (M3). See [docs/TASKS.md](docs/TASKS.md) for progress.

## Why

Freshers have no work history, so their resume rests on projects, internships and campus roles. Three things usually go wrong:

- **Format:** photos, tables and two-column templates confuse ATS parsers.
- **Content:** "made a chatbot using LangChain" instead of an impact-focused bullet.
- **Targeting:** editing a LaTeX file by hand for every role is slow, so most people send one generic resume.

This project keeps the data (filled once) separate from the design (LaTeX templates), and uses AI only for the hard writing.

## Features

**Phase 1 (MVP)**
- Section-wise form with autosave (Education with CGPA and Class X/XII, Projects, Internships, Positions of Responsibility, and more)
- Live PDF preview in a split view
- ATS-safe LaTeX templates plus one campus-style template; switching templates keeps your data
- AI bullet generator from free text, a GitHub repo URL, or guided Q&A, with a fact check so it never invents numbers or tech
- One-page overflow warning with "Shorten with AI"
- Multiple resume versions per role
- PDF export named `Name_Role_Resume.pdf`

**Phase 2**
- Score a job description match, with the matched and missing skills listed
- AI tailoring with a diff review before any change is applied
- Job search via public APIs (Greenhouse, Lever, Adzuna/JSearch)
- Application tracker

## Architecture

```
Next.js web app ──REST──▶ FastAPI backend ──▶ PostgreSQL
                               │
                               ├──▶ Compiler service (Tectonic, sandboxed, no network)
                               ├──▶ Groq API (bullets, shorten, tailor)
                               └──▶ GitHub API (repo context)
```

Users never write LaTeX. Every field is escaped before rendering, and compiles run in an isolated container with a timeout. Full design: [docs/HLD.md](docs/HLD.md).

## Tech stack

| Layer | Choice |
|-------|--------|
| Frontend | Next.js, TypeScript, TanStack Query, React Hook Form, react-pdf, Tailwind |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic, Jinja2 |
| Database | PostgreSQL (JSONB) |
| Compiler | Tectonic in Docker |
| AI | Groq, `openai/gpt-oss-120b` (free tier, behind a swappable adapter) |
| Hosting | One VPS, Docker Compose, Caddy |

## Planned repo layout

```
backend/    FastAPI app (api, services, domain, adapters, templates)
compiler/   Sandboxed LaTeX compiler service
web/        Next.js frontend
docs/       HLD, task plan, decision records
```

## Getting started

Prerequisites: Docker, [uv](https://docs.astral.sh/uv/) (`brew install uv`), and Node 24 with pnpm (`corepack enable pnpm`).

```bash
# 1. Start Postgres and the sandboxed compiler (+ a localhost-only dev proxy to it)
docker compose up -d --wait db
docker compose --profile dev up -d --wait compiler-proxy   # first build ~3 min

# 2. Backend
cd backend
cp ../.env.example .env
uv sync
uv run uvicorn app.main:app --reload --no-access-log

# 3. Check it
curl localhost:8000/api/v1/health      # {"status":"ok","db":"ok","compiler":"ok"}
open http://localhost:8000/docs        # Swagger UI: create a resume, then
                                       # POST /resumes/{id}/compile, GET /resumes/{id}/export

# 4. Frontend (another terminal)
cd web
pnpm install
pnpm dev                               # http://localhost:3000, proxies /api/* to :8000
```

The browser only talks to the Next server, which forwards `/api/*` to FastAPI (set `API_URL` if the API is not on `127.0.0.1:8000`). On Windows, keep `--reload` on uvicorn: without it uvicorn uses the Proactor event loop, which async psycopg cannot run on.

AI bullets (M3) need a Groq key in `backend/.env` (`GROQ_API_KEY`, free at https://console.groq.com/keys). Without it the app works and the AI endpoints answer 503. A `GITHUB_TOKEN` (read-only) lifts the GitHub limit from 60 to 5000 requests/hour and allows private repos. From `backend/`:

```bash
uv run python -m scripts.llm_smoke                                   # one real model call
GITHUB_TOKEN=$(gh auth token) uv run python -m scripts.eval_bullets  # eval set, after every prompt change
curl localhost:8000/api/v1/metrics/ai                                # acceptance rate (gate M3: >= 0.7)
```

API types for the frontend are generated from the backend, so a model change breaks the frontend build instead of production:

```bash
cd backend && uv run python -m scripts.export_openapi   # writes web/openapi.json
cd web && pnpm gen:api                                  # writes src/lib/api/schema.d.ts
```

Frontend checks (from `web/`): `pnpm lint && pnpm format:check && pnpm typecheck && pnpm build`. End-to-end tests run against the real stack (db, compiler, API running): `pnpm exec playwright install chromium` once, then `pnpm e2e`.

Tests and checks (from `backend/`):

```bash
uv run pytest                          # all tests (needs db; uses <db>_test, never your dev data)
uv run pytest -m "not integration"     # unit tests only, no Docker needed
uv run ruff check . && uv run ruff format . && uv run mypy app tests
```

Compiler sandbox and attack tests (from the repo root): `docker compose --profile test run --rm compiler-test`.

Install the git hooks once, from the repo root: `uv run --directory backend pre-commit install`.

## Docs

- [High-level design](docs/HLD.md)
- [Build plan and tasks](docs/TASKS.md)
