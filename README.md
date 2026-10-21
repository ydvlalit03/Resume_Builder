# Fresher Resume Builder

A resume builder for Indian tech freshers. You fill in your data once and get one-page, ATS-safe LaTeX resumes. AI writes your project bullets, and later versions will tailor the resume to each job.

> **Status:** design done, build starting. Nothing runs yet. See [docs/TASKS.md](docs/TASKS.md) for progress.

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
                               ├──▶ Gemini API (bullets, shorten, tailor)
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
| AI | Gemini Flash (behind a swappable adapter) |
| Hosting | One VPS, Docker Compose, Caddy |

## Planned repo layout

```
backend/    FastAPI app (api, services, domain, adapters, templates)
compiler/   Sandboxed LaTeX compiler service
web/        Next.js frontend
docs/       HLD, task plan, decision records
```

## Getting started

Setup instructions will be added once milestone M0 is done (Docker Compose, backend skeleton, CI).

## Docs

- [High-level design](docs/HLD.md)
- [Build plan and tasks](docs/TASKS.md)
