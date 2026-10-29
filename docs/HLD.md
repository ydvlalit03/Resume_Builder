# HLD: Fresher Resume Builder + Job Search

Source: `PRD_Fresher_Resume_Builder.pdf` (Oct 19, 2026). This document turns the PRD into a buildable design. Phase 1 (MVP) is designed in detail. Phase 2 is designed at interface level only, and Phase 3 is out of scope.

---

## 1. What we are building, in one paragraph

The user fills structured resume data (JSON) once. The backend validates it, escapes it, and renders it into a LaTeX template (Jinja2). A separate sandboxed compiler turns the `.tex` into a PDF and reports the page count. AI is used in only two places: writing project bullets (from text, a GitHub repo, or Q&A) and shortening bullets when the resume overflows one page. Every AI output is fact-checked against its input before the user sees it.

**Core principle: data ≠ design.** The data lives in the database. Templates are code in the repo. The user never writes LaTeX.

---

## 2. Requirements summary

### Functional (Phase 1)
| ID | Requirement | Priority |
|----|-------------|----------|
| F1 | Section-wise form (Contact, Education, Internships, Projects, Skills, Achievements, PoR, Areas of Interest), autosave | P0 |
| F2 | Split view, live PDF preview, recompile 2 s after typing stops or on Refresh | P0 |
| F3 | 2 ATS-safe + 1 campus template; switching keeps all data | P0 |
| F4 | AI bullets: exactly 3, ≤ ~110 chars, no invented numbers or tech | P0 |
| F5 | Text-selectable PDF export named `Name_Role_Resume.pdf` | P0 |
| F6 | Warn if > 1 page, show 3 longest bullets, "Shorten with AI" | P1 |
| F7 | Duplicate a resume per role | P1 |
| F8 | Reorder / hide sections per version | P2 |

### Non-functional
| Concern | Target | How we meet it |
|---------|--------|----------------|
| Preview latency | < 3 s per compile | Warm compiler, pre-downloaded TeX bundle, content-hash cache, 2 s debounce |
| Security | No code execution from user input | No raw LaTeX from users, escaping on every field, shell-escape off, isolated container with no network, timeout, memory limit |
| Correctness of AI | 0 invented numbers or tech names | Prompt rules + structured output + post-check + `[X%]` placeholders |
| ATS parsing | All sections and contact fields extracted | Single-column templates, standard headings, ligatures off under XeTeX, test in 2–3 ATS checkers ([decision 001](decisions/001-tex-engine.md)) |
| Scale | 1 user (Lalit), maybe a few friends | One VPS, Docker Compose |
| Cost | Low | Small model, daily cap on AI calls, cache compiles |

---

## 3. System architecture

```mermaid
flowchart TB
    subgraph Browser
        WEB["Next.js web app<br/>forms · template picker · PDF.js preview"]
    end

    subgraph VPS["One VPS (Docker Compose)"]
        PROXY["Caddy<br/>TLS + basic auth"]
        API["FastAPI backend<br/>CRUD · render · AI orchestration"]
        COMP["Compiler service<br/>Tectonic, sandboxed<br/>no network, 10 s timeout"]
        DB[("PostgreSQL<br/>resumes (JSONB), events")]
        CACHE[("PDF cache<br/>volume, key = sha256")]
    end

    LLM["Groq API"]
    GH["GitHub REST API"]
    JOBS["Job APIs (Phase 2)<br/>Greenhouse · Lever · Adzuna/JSearch"]

    WEB -->|HTTPS REST/JSON| PROXY --> API
    API --> DB
    API -->|"rendered .tex only"| COMP
    API --> CACHE
    API --> LLM
    API --> GH
    API -.-> JOBS
```

### Components and their single responsibility

| Component | Owns | Does NOT do |
|-----------|------|-------------|
| **Web app** (Next.js) | UI state, forms, debounce, PDF display | Never builds LaTeX, never calls LLM/GitHub directly |
| **Backend API** (FastAPI) | Validation, persistence, rendering, escaping, AI prompts, fact-check, cache | Never runs TeX in its own process |
| **Compiler service** | `.tex` → PDF + page count | Has no DB access, no network, no secrets |
| **PostgreSQL** | Resume documents, versions, AI events, metrics | — |
| **PDF cache** | Compiled PDFs keyed by content hash | — |

**Why a separate compiler service, not a subprocess inside the API?** TeX is a Turing-complete language. Even with escaping, a template bug or a TeX edge case can loop forever or eat memory. Putting it in its own container means a hung compile cannot take down the API, and the container has no network and no secrets to leak.

---

## 4. Backend internal structure

Layered architecture, so each layer can be tested on its own:

```
backend/
  app/
    main.py                 # FastAPI app, middleware, router wiring
    config.py               # pydantic-settings, env vars
    api/                    # HTTP layer: routers, request/response models only
      resumes.py
      templates.py
      compile.py
      ai.py
    domain/                 # Pure Python, no I/O. Easiest to unit test.
      resume_schema.py      # Pydantic models for resume JSON (source of truth)
      latex_escape.py
      factcheck.py
      filename.py
    services/               # Business logic, orchestrates domain + adapters
      resume_service.py
      render_service.py
      compile_service.py
      bullet_service.py
    adapters/               # Talks to the outside world, behind interfaces
      db/ (models.py, repo.py)
      compiler_client.py
      llm/ (base.py, groq.py, fake.py)
      github_client.py
    templates/              # LaTeX templates + metadata
      jake_ats/ (template.tex.j2, meta.yaml)
  migrations/               # Alembic
  tests/ (unit/, integration/, fixtures/)
compiler/
  Dockerfile
  server.py                 # tiny HTTP server: POST /compile
web/
  (Next.js app)
docker-compose.yml
```

Rule of thumb: `api` → `services` → `domain` + `adapters`. `domain` imports nothing from the other layers.

---

## 5. Data model

### 5.1 Resume document (JSONB), the source of truth

Defined once as Pydantic models in `domain/resume_schema.py`. The frontend's TypeScript types are generated from the OpenAPI spec, so the schema exists in exactly one place.

```jsonc
{
  "basics": {
    "name": "Lalit", "email": "...", "phone": "...", "location": "...",
    "links": [{ "label": "GitHub", "url": "https://github.com/..." }]
  },
  "summary": "IIT Roorkee B.Tech ... working across operations and AI: ...",  // optional, ≤ 400 chars; always first, hide via layout.hidden

  "education": [{
    "id": "edu_1", "institution": "IIT Roorkee", "degree": "BS Physics",
    "grade": { "type": "cgpa", "value": 8.1, "scale": 10 },   // or { "type": "percentage", "value": 87 }
    "startYear": 2023, "endYear": 2027, "expected": true
  }],
  "schooling": [{ "id": "sch_1", "level": "XII", "board": "CBSE", "score": "87%", "year": 2021 }],
  "internships": [{ "id": "...", "company": "...", "role": "...", "start": "2025-05", "end": "2025-07", "location": "...", "bullets": [/* Bullet */] }],
  "projects": [{
    "id": "prj_1", "title": "...", "context": "hackathon",       // course | club | hackathon | personal
    "contextDetail": "STC, IIT Roorkee",
    "stack": ["LangChain", "Pathway"], "repo": "https://github.com/...", "liveUrl": null,
    "start": "2025-01", "end": "2025-03",
    "bullets": [{ "id": "b1", "text": "...", "hidden": false, "source": "ai" }]  // source: ai | manual
  }],
  "positions": [{ "id": "...", "role": "...", "org": "...", "start": "...", "end": "...", "bullets": [] }],
  "skills": [{ "id": "...", "category": "Languages", "items": ["Python", "C++"] }],
  "achievements": [{ "id": "...", "text": "..." }],
  "interests": ["Machine Learning", "Distributed Systems"],
  "layout": {                                   // F8: per-version section order and visibility
    "order": ["education", "internships", "projects", "skills", "positions", "achievements", "interests"],
    "hidden": []
  }
}
```

Design choices worth noting:
- **Every list item and every bullet has a stable `id`.** This makes reordering, hiding, regenerating a single bullet, and (Phase 2) diffing possible without index bugs.
- **`grade` is a tagged union** (`cgpa` vs `percentage`), so a CGPA of 8.1 can never be shown as "8.1%".
- `skills` is a list of categories instead of the PRD's `{}`, so order is explicit.
- Hidden bullets are stored but filtered out at render time.

### 5.2 Database tables (PostgreSQL)

```mermaid
erDiagram
    RESUMES ||--o{ AI_GENERATIONS : has
    AI_GENERATIONS ||--o{ BULLET_EVENTS : has
    RESUMES ||--o{ METRIC_EVENTS : has
    RESUMES ||--o| RESUMES : "duplicated_from"

    RESUMES {
        uuid id PK
        text title "e.g. ML Engineer"
        text role_label "used in export filename"
        text template_id "e.g. jake_ats"
        jsonb data "resume document"
        int schema_version "for future migrations"
        int version "optimistic lock, +1 per write"
        uuid duplicated_from FK
        timestamptz created_at
        timestamptz updated_at
        timestamptz deleted_at "soft delete"
    }
    AI_GENERATIONS {
        uuid id PK
        uuid resume_id FK
        text kind "bullets | transform | shorten"
        text input_type "text | github | qa"
        jsonb input "what we sent"
        jsonb output "what model returned"
        jsonb factcheck "violations found and fixed"
        text model
        int latency_ms
        int tokens_in
        int tokens_out
        timestamptz created_at
    }
    BULLET_EVENTS {
        uuid id PK
        uuid generation_id FK
        int bullet_index
        text action "accepted | edited | regenerated | discarded"
        timestamptz created_at
    }
    METRIC_EVENTS {
        uuid id PK
        uuid resume_id FK
        text name "version_created | pdf_exported | compile"
        jsonb props
        timestamptz created_at
    }
```

- **Versions = rows** (as the PRD says). F7 "duplicate" copies `data` into a new row with `duplicated_from` set.
- **Templates are not in the DB.** They are files in the repo with a `meta.yaml` (name, ATS badge, max bullet chars, version). Changing a template is a code change with review, never user data.
- `AI_GENERATIONS` + `BULLET_EVENTS` give the "≥ 70 % accepted" metric directly. `METRIC_EVENTS` gives "time from new version to PDF export".
- Phase 2 adds `jobs`, `applications`, `tailor_proposals` (see §10).

---

## 6. API design (Phase 1)

Conventions:
- Base path `/api/v1`. JSON everywhere except PDF downloads.
- Errors use one shape (RFC 7807 style): `{ "type", "title", "status", "detail", "errors": [...] }`.
- **Optimistic locking for autosave:** `PUT` must send the `version` it last saw. If the DB has a newer one, the API returns `409 Conflict`. This prevents two tabs from silently overwriting each other.
- Every response carries `X-Request-Id` for log correlation.

### 6.1 Resumes
| Method | Path | Purpose | Notes |
|--------|------|---------|-------|
| GET | `/health` | Liveness + DB + compiler reachability | Used by Docker healthcheck |
| GET | `/resumes` | List versions (id, title, template, updated_at) | No `data` in list, keeps it small |
| POST | `/resumes` | Create (empty or from JSON import) | 201 + `Location` header |
| GET | `/resumes/{id}` | Full resume incl. `data` and `version` | |
| PUT | `/resumes/{id}/data` | Replace the whole document (autosave) | Body `{ version, data }`; 409 on stale version; 422 on schema errors |
| PATCH | `/resumes/{id}` | Change metadata: `title`, `role_label`, `template_id` | Switching template = just this field (F3) |
| POST | `/resumes/{id}/duplicate` | F7, copy into a new version | Body `{ title, role_label }` |
| DELETE | `/resumes/{id}` | Soft delete | 204 |

**Why `PUT` the whole document instead of field-level `PATCH`?** The document is small (< 50 KB), the client already holds all of it, and a full replace with a version check is simple and has no merge bugs. JSON Patch would be a later optimisation if it is ever needed.

### 6.2 Templates, render, compile, export
| Method | Path | Purpose |
|--------|------|---------|
| GET | `/templates` | `[{ id, name, ats: "safe" \| "not_optimised", thumbnail, max_bullet_chars }]` |
| GET | `/resumes/{id}/tex` | Rendered `.tex` (debugging and learning, very handy) |
| POST | `/resumes/{id}/compile` | Render + compile → `{ pdf_id, page_count, cached, compile_ms, overflow: { longest_bullets: [...] } \| null }` |
| GET | `/pdfs/{pdf_id}` | Cached PDF bytes (`application/pdf`, immutable caching headers) |
| GET | `/resumes/{id}/export` | Final PDF with `Content-Disposition: attachment; filename="Lalit_ML_Engineer_Resume.pdf"`; logs `pdf_exported` metric |

`pdf_id` = `sha256(rendered_tex + template_version + compiler_version)`. Same input means the same id, so the cache is automatically correct and the browser can cache `/pdfs/{id}` forever.

As built (T1.8):
- `compiler_version` comes from the compiler's `GET /health` (`"tectonic 0.15.0"`) and is cached per API process. Fields are hashed with a NUL separator.
- Cache: `<PDF_CACHE_DIR>/<id[:2]>/<id>.pdf` plus `<id>.json` (`{"page_count": n}`), written atomically (temp file + rename). The page count is read from the PDF with `pypdf`. `GET /pdfs/{id}` sends `Cache-Control: public, max-age=31536000, immutable` and `ETag`, answers `If-None-Match` with 304, and returns 404 for any id that is not 64 lowercase hex characters (this also blocks path traversal).
- Compile errors use the shared error shape: `422 compile_failed` (with `log`), `504 compile_timeout`, and `503 compiler_unavailable` (with `Retry-After`). The client retries only connection errors and 503 "busy", never 422 or 504.
- Measured on `lalit.json`: first compile ~1.5 s, identical recompile ~4–19 ms (`cached: true`).
- Export (T1.9): it compiles through the same cache, so exporting what was previewed costs no compile. The filename comes from `domain/filename.py`. Whitespace, dots and slashes become `_`, and only letters, combining marks and digits in any script plus `_ -` survive, so Devanagari names keep their vowel signs and no quote or newline can reach the header. The header carries an ASCII `filename=` fallback, plus `filename*=UTF-8''…` when the name is not ASCII (RFC 6266). The response is `Cache-Control: no-store`, because the same URL serves new bytes after every save. A `metric_events` row `pdf_exported` is written with `{pdf_id, page_count, template_id, cached, filename}`, and a failed compile records nothing.

### 6.3 AI
| Method | Path | Body → Response |
|--------|------|-----------------|
| POST | `/ai/bullets` | `{ resume_id, item_id, input: { type: "text", text } \| { type: "github", url } \| { type: "qa", what, tech, result, numbers } }` → `{ generation_id, bullets: [{ text, placeholders: [{start,end}], violations_fixed: [...], warnings: [...] }] }` (exactly 3) |
| POST | `/ai/bullets/transform` | `{ generation_id?, resume_id, item_id, bullet_text, action: "regenerate" \| "shorter" \| "more_technical" }` → `{ generation_id, bullet }` |
| POST | `/ai/shorten` | `{ resume_id, bullet_ids: [...] }` → `{ generation_id, bullets: [{ bullet_id, original, proposal }], unchanged: [...] }`, every proposal shorter than its original (user accepts) |
| POST | `/ai/events` | `{ generation_id, bullet_index, action }` → 204 |
| GET | `/github/context?url=` | Debug: shows exactly what we feed the model from a repo |

`item_id` is the id of a project, internship or position: all three have bullets.

AI endpoints never write to the resume directly. They return proposals, and the frontend saves accepted ones through `PUT /resumes/{id}/data`. **One write path** for resume data keeps things simple and safe.

---

## 7. Key flows

### 7.1 Edit → preview (F1 + F2)

```mermaid
sequenceDiagram
    participant U as User
    participant W as Web
    participant A as API
    participant D as DB
    participant C as Compiler

    U->>W: types in form
    W->>W: debounce 1 s (save), 2 s (compile)
    W->>A: PUT /resumes/{id}/data {version: 7, data}
    A->>A: Pydantic validate
    A->>D: UPDATE ... WHERE id=? AND version=7
    D-->>A: 1 row (else → 409)
    A-->>W: 200 {version: 8}
    W->>A: POST /resumes/{id}/compile
    A->>A: filter hidden → escape → Jinja2 render → hash
    alt cache hit
        A-->>W: {pdf_id, page_count, cached: true}
    else miss
        A->>C: POST /compile {tex}
        C-->>A: PDF bytes (or error log)
        A->>A: count pages, store in cache
        A-->>W: {pdf_id, page_count, cached: false, overflow?}
    end
    W->>A: GET /pdfs/{pdf_id}
    W->>U: PDF.js renders, overflow banner if page_count > 1
```

The frontend must drop stale compile responses (if compile #5 returns after #6 was sent, ignore #5). Use an incrementing request counter or `AbortController`.

### 7.2 Rendering pipeline (the security-critical path)

```
resume JSON (validated by Pydantic)
  → apply layout (order, hidden sections, hidden bullets)
  → Jinja2 render, with every {{ }} value auto-escaped through finalize=latex_escape
  → .tex string
  → hash → cache lookup → compiler
```

**Escaping, done safely by default:**
- Configure Jinja2 with LaTeX-safe delimiters (`((( var )))`, `((* for *))`, `((# comment #))`), and **`finalize=latex_escape`**, so every interpolated value is escaped automatically. Forgetting to escape becomes impossible, which is better than calling `|e` by hand in each template.
- Single-pass regex replacement (not chained `.replace()`, which double-escapes): `\ → \textbackslash{}`, `& % $ # _ { }` → backslash-prefixed, `~ → \textasciitilde{}`, `^ → \textasciicircum{}`. Also normalise `<`, `>`, and Unicode quotes and dashes.
- URLs go through a separate `latex_url` filter (for `\href`, where `%` and `#` need different handling).
- Tests: a "nasty strings" fixture (`100% & $5_000 #1 {x} ~^\`, `\input{/etc/passwd}`, `\write18{rm -rf /}`, emoji, Hindi text) plus property-based tests (Hypothesis): *for any string, the rendered output compiles and the extracted PDF text contains the original.*

### 7.3 AI bullet generation (F4)

```mermaid
flowchart LR
    IN["Input<br/>text | GitHub URL | Q&A"] --> COL["Collect context<br/>(GitHub: README, languages,<br/>top-level dirs, last 30 commits)"]
    COL --> P["Prompt + JSON schema<br/>exactly 3 bullets, XYZ format,<br/>≤ N chars, strong verb"]
    P --> LLM["Groq gpt-oss-120b<br/>(strict structured output)"]
    LLM --> V["Validate shape<br/>count=3, length, verb"]
    V --> FC["Fact check<br/>numbers ⊆ input?<br/>tech names ⊆ input?"]
    FC -->|numbers fail| FIX["Replace with [X%]"]
    FC -->|tech fail| RETRY["Retry once with feedback,<br/>else drop the term"]
    FIX --> OUT["Return bullets +<br/>placeholder spans"]
    RETRY --> OUT
    FC -->|pass| OUT
```

**Fact checker (pure function, heavily unit tested):**
- *Numbers:* regex-extract numeric tokens from the output (`\d+(\.\d+)?\s*(%|x|k|ms|s|users)?`). Each must appear in the normalised input text. Violations are replaced with `[X%]` (or `[X]` for non-percentages).
- *Tech names:* keep a curated tech lexicon (~500 terms: languages, frameworks, cloud, DBs) with aliases (`postgres` = `PostgreSQL`). Any lexicon term in the output must appear in the input. Also flag capitalised CamelCase tokens that are not in the input or in a list of common English words. On violation, retry once with "Do not mention X", and if it still fails, remove the term.
- Record every violation in `ai_generations.factcheck`. That data shows how often the model lies and whether prompt changes help.

**Max length per template:** "~110 chars fits one line" depends on font and margins. Store `max_bullet_chars` in each template's `meta.yaml` and pass it to the prompt and validator.

**GitHub context:** `GET /repos/{o}/{r}`, `/readme`, `/languages`, `/contents/`, `/commits?per_page=30`. Use a token (5 000 req/hr instead of 60). Truncate the README (e.g. 6 000 chars). Cache by `repo + default-branch HEAD sha`.

**LLM adapter:** a `LLMClient` interface (`generate_json(prompt, schema) -> dict`) with a `GroqClient` (OpenAI-compatible chat completions, strict JSON schema) and a `FakeLLMClient` for tests. Swapping models is a one-line config change, which is what the PRD asks for.

### 7.4 Overflow (F6)

After every compile with `page_count > 1`: the API computes the three longest **visible** bullets (by rendered char length) and returns them in `overflow`. The UI shows a banner with "Shorten with AI" → `POST /ai/shorten` → user accepts → save → recompile. This loop repeats until the resume fits.

---

## 8. Compiler service design

| Aspect | Decision |
|--------|----------|
| Engine | Tectonic (single binary, XeTeX-based) |
| Packages | **Pre-download the bundle at image build time** by compiling every template once during `docker build`. At runtime the container has **no network**. This fixes a conflict in the PRD: "fetches packages on demand" vs "sandboxed". |
| API | `POST /compile` body `{ tex: string }` → `200 application/pdf` with `X-Page-Count`, or `422 { log }` on a TeX error, or `504` on timeout |
| Isolation | Non-root user, read-only root FS, fresh temp dir per job, `network_mode: none` (API reaches it over an internal-only Docker network), memory limit (512 MB), CPU limit, pids limit |
| TeX safety | Shell-escape off (Tectonic default), `--untrusted` (disables known-insecure features; note it does **not** block reading absolute paths, so the container must hold no secrets), `--only-cached` (no network), 10 s hard timeout (kill the process group) |
| Concurrency | Semaphore (e.g. 2 concurrent compiles). Extra requests wait briefly or return 503. |
| Warm | Long-running process, not one container per compile. A cold start would blow the 3 s budget. |

Defence in depth: (1) users never send LaTeX, (2) every value is escaped, (3) the compiler runs untrusted mode with no shell-escape, (4) the container has no network, no secrets, and resource limits. Any one layer can fail without a breach.

ATS-safe template preamble must include:
```latex
\input{glyphtounicode}
\pdfgentounicode=1   % pdfTeX only. Tectonic uses XeTeX, so verify text extraction with pdftotext instead.
```
**Note:** `\pdfgentounicode` is a pdfTeX primitive. Tectonic is XeTeX-based and handles Unicode extraction differently (it usually works out of the box with `fontspec`). Verify with `pdftotext` in week 1, before deciding. If extraction is bad, the fallback is pdfLaTeX from a slim TeX Live image.

**Resolved (T1.7):** Tectonic stays. `pdftotext` recovers every field, *provided* common ligatures are turned off (`Ligatures={TeX,NoCommon}`), because XeTeX otherwise extracts "ffi" as one U+FB03 code point and breaks keyword matching. pdfLaTeX fails the whole compile on any non-Latin character. Templates keep `\pdfgentounicode` inside `\ifPDFTeX` so they still compile on Overleaf. Full evidence: [decision 001](decisions/001-tex-engine.md).

---

## 9. Frontend design

| Concern | Choice |
|---------|--------|
| Framework | Next.js (App Router), TypeScript |
| Server state | TanStack Query (cache, retries, mutations) |
| Forms | React Hook Form + Zod (Zod schemas generated or hand-mirrored from OpenAPI) |
| API types | `openapi-typescript` generates types from FastAPI's `/openapi.json`, so backend changes break the frontend build instead of production |
| PDF | `react-pdf` (PDF.js wrapper) |
| Styling | Tailwind + a small component kit (shadcn/ui) |

Pages:
- `/` lists resume versions and has "New" and "Duplicate".
- `/resumes/[id]` is the split-view editor: section tabs on the left, PDF on the right, template picker with ATS badge, Refresh, Export, an overflow banner, and an AI panel per project.

Client behaviour:
- Autosave: debounce 1 s, send `version`, and on 409 show "changed elsewhere, reload".
- Compile: debounce 2 s after the last successful save, and ignore out-of-order responses.
- `[X%]` placeholders are highlighted, and the Export button warns if any remain.

---

## 10. Phase 2 (interface level)

| Feature | Design sketch |
|---------|---------------|
| JD match score | `POST /match { resume_id, jd_text }` → extract skills from the JD (lexicon + LLM), compare with resume skills and bullets, `score = weighted matched / total`. Return `{ score, matched: [...], missing: [...] }`. The score must be explainable, never a black-box number. |
| Tailor | `POST /tailor { resume_id, jd_text }` → `tailor_proposals` row with a list of edits `{ edit_id, path: "projects[prj_1].bullets[b2].text", before, after }`. `POST /tailor/{id}/apply { accepted_edit_ids }` creates a **new resume version**. The same fact checker runs on every `after`. Stable ids from §5.1 make the diff paths reliable. |
| Job search | `JobSource` interface (`search(query) -> [Job]`) with `GreenhouseSource`, `LeverSource`, `AdzunaSource`. A periodic job (APScheduler or cron) fetches and stores into `jobs`. Ranking: remote filter, then YC flag (from a YC company list), then recency. |
| Tracker | `applications { id, job_id?, resume_id, company, title, url, stage, applied_at, updated_at, notes }` with stage enum `saved → applied → oa → interview → offer / rejected`, plus `PATCH /applications/{id}` to move between stages and a stage-history table for response-rate metrics. |

---

## 11. Cross-cutting concerns

- **Access control.** The PRD says no login, but a public VPS with no auth means anyone can spend your Groq quota and hit your compiler. Put **HTTP basic auth in Caddy** (or a single static API token) in front of everything. It takes 5 minutes and is not "login/accounts".
- **Rate limits.** Daily cap on AI calls (e.g. 200/day) stored in the DB, plus a per-minute limit on compile.
- **Logging.** Structured JSON logs (`structlog`) with `request_id`, route, status, latency, and for compiles `cached` and `compile_ms`. This gives the "< 3 s compile" metric from server logs.
- **Config and secrets.** `.env` (never committed) and `pydantic-settings`. Secrets are `GROQ_API_KEY`, `GITHUB_TOKEN`, and `DATABASE_URL`. The compiler gets none of them.
- **Migrations.** Alembic for tables. `schema_version` in each resume for JSON shape changes, with an upgrade function per version.
- **Backups.** Nightly `pg_dump` to a second location. The resume data is the only thing that cannot be recreated.
- **Testing pyramid.** Many unit tests (escape, fact-check, filename, schema), integration tests (API + real Postgres via testcontainers, real compiler container), a few E2E tests (Playwright: fill form → preview → export).
- **CI.** GitHub Actions: lint (ruff, eslint), type check (mypy/pyright, tsc), tests, and build of the Docker images.

---

## 12. Decisions and trade-offs

| Decision | Chosen | Alternative | Why |
|----------|--------|-------------|-----|
| Versioning model | Full copy per version (F7) | Base profile + per-version overrides | Simple, no merge logic. Cost: editing your phone number in one version does not update the others. Revisit if it hurts. |
| Autosave | Full-document `PUT` + optimistic lock | JSON Patch / CRDT | Small doc, single user. Simplest correct option. |
| Compile call | Synchronous HTTP to a warm compiler | Job queue (Celery/RQ) + polling | < 3 s target, 1 user. A queue adds moving parts with no benefit at this scale. |
| PDF cache | Disk volume keyed by sha256 | Redis / S3 | Zero extra services. |
| Templates | Files in the repo | DB rows | Templates are code, reviewed and versioned with git. |
| Escape strategy | Jinja2 `finalize` auto-escape | Manual filter per variable | Safe by default. |
| Tech-name check | Lexicon + heuristic | Ask a second LLM to verify | Deterministic, free, testable. An LLM judge can be added later. |

---

## 13. Issues found in the PRD (to resolve early)

1. **Tectonic "fetches packages on demand" conflicts with a sandboxed, no-network compiler.** Fix: pre-warm the bundle at image build (§8).
2. **`\pdfgentounicode=1` is pdfTeX-only, but Tectonic is XeTeX.** Verify ATS text extraction in week 1 (§8). *Resolved in T1.7: keep Tectonic, ligatures off ([decision 001](decisions/001-tex-engine.md)).*
3. **"No login" on a public VPS** exposes the AI quota and compiler. Fix: basic auth (§11).
4. **"~110 chars = one line"** depends on the template. Make it per-template config (§7.3).
5. **The XYZ format requires "measured by Y"**, but most fresher projects have no numbers, so most bullets will carry `[X%]`. Consider letting the prompt use a qualitative result ("reducing manual review") when no number exists, and keep `[X%]` only where a number clearly belongs.
6. **"Fill once" vs "versions as full copies"** pull in opposite directions (§12). Acceptable for the MVP, but know the trade-off.
7. **Cache key** must include the template version and compiler version, not just data + template id. Otherwise a template fix will serve stale PDFs.
8. **Jake's Resume licence**: the upstream repo is commonly listed as MIT. Confirm in the repo before adapting and keep the credit.
