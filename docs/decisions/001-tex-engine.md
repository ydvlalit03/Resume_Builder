# 001: TeX engine: Tectonic (XeTeX), with ligatures off

- **Status:** Accepted (2026-10-24). Enhancv confirmed parsing. Template 1.2.0 re-check and a second checker are pending (see the end).
- **Task:** T1.7 · HLD §8, §13.2
- **Decision:** Keep **Tectonic 0.15.0** (XeTeX) as the compiler engine. In ATS templates, turn off common ligatures (`Ligatures={TeX,NoCommon}`). pdfLaTeX is not needed as a fallback.

## Question

HLD §8 picked Tectonic but flagged a risk: `\pdfgentounicode=1` (Jake's Resume's ATS fix) is pdfTeX-only. If text from a Tectonic PDF extracts badly, ATS parsers will misread resumes, and we should switch to pdfLaTeX.

## Method

1. Rendered `jake_ats` with three inputs:
   - `lalit.json` (real data).
   - `nasty.json` (special characters, accents, CJK).
   - `probe`, which is `lalit` plus a bullet full of ligature words ("Fine-tuned an efficient offline workflow for affiliated official traffic flows: fi ff fl ffi ffl") and an achievement with quotes, dashes and every escaped character.
2. Compiled each one with:
   - **Tectonic 0.15.0**, in the real sandboxed `resume-compiler` image (`--untrusted --only-cached`, no network).
   - **pdfLaTeX** (TeX Live 2026, `texlive/texlive:latest-small` + `titlesec enumitem fancyhdr babel-english preprint cm-super`, which is close to Overleaf).
3. Extracted text with `pdftotext` (poppler 26.07, `-enc UTF-8`), and checked fonts with `pdffonts`.
4. A script checked that every visible field (name, contact, links, institutions, roles, every bullet, skills, and so on) appears in the extracted text. Two normalisations count as faithful rendering, not data loss: TeX dashes (`--` → –) and curly apostrophes. The script also counted ligature code points (U+FB00–FB04), split words like `F rameworks`, and bullet glyphs (•).

## Results

### Before the fix (template 1.0.0, ligatures on)

| | Tectonic | pdfLaTeX |
|---|---|---|
| `lalit`: fields found | 47 / 47 | 47 / 47 |
| `probe`: fields found | **48 / 49**. The ligature bullet is missing: `efficient` came out as `e` + U+FB03 + `cient` | 49 / 49 (`glyphtounicode` splits ligatures) |
| `nasty` | Compiles. 37 / 38: only the bullet with 日本語 fails, because Latin Modern has no CJK glyphs | **Does not compile:** `Unicode character 日 (U+65E5) not set up for use with LaTeX` |
| Fonts | CID fonts, all with ToUnicode | Type 1 with ToUnicode, but only with `cm-super`. Without it: **Type 3 bitmap fonts, no ToUnicode** |
| Bullets (•), `$#&%_{}~^\<>` | Correct | Correct |
| Split words (`F rameworks`) | None (that was a pypdf artifact) | None |

### After the fix (template 1.1.0, `Ligatures={TeX,NoCommon}`)

| | Tectonic | pdfLaTeX |
|---|---|---|
| `lalit` | 47 / 47, 1 page | 47 / 47, 1 page |
| `probe` | **49 / 49**, 0 ligature code points | 49 / 49 |
| `nasty` | 37 / 38 (CJK glyphs only) | Does not compile |

### Cost

| | Tectonic image | TeX Live small + packages |
|---|---|---|
| Image size | **345 MB** | 2.34 GB (before extra packages) |
| Compile `lalit` (container-local files) | 1.9–2.3 s cold process, 1.1–1.4 s in the warm server | ~0.6 s (single pass) |

## Why Tectonic

1. **Text extraction is now as good as pdfLaTeX** for every Latin-script field, including ligature words, bullets and all escaped characters.
2. **Unicode does not break the build.** One non-Latin character (a Hindi name, a CJK word, an emoji) makes pdfLaTeX fail the whole compile. Tectonic still produces the PDF and only drops the missing glyph. For a product where users type free text, "always produces a PDF" matters more than ~1 s.
3. **Fits the sandbox design.** One static binary, a 345 MB image, a bundle pre-warmed at build time with `--only-cached` at runtime (T1.6). A pdfLaTeX image is about 7x larger.
4. **Speed is within budget.** The < 3 s target holds, and T1.8's content-hash cache makes repeat compiles nearly free.

## Consequences

- `jake_ats` 1.1.0 loads Latin Modern **by file name** (`\setmainfont{lmroman10}[Extension=.otf, …]`). Loading by font name (`Latin Modern Roman`) made Tectonic scan system fonts, which is not reproducible. One cost: optical sizes (`LMRoman12` for large text) are gone. The name heading is a scaled 10 pt design. Visually minor.
- Fi/ff/fl are printed as separate letters. This is a small typographic cost, and it is the right trade for ATS.
- Every future ATS template must use the same font setup. `test_xetex_ligatures_are_off_for_ats` guards `jake_ats`.
- **Known gap:** scripts outside Latin Modern (CJK, Devanagari) render as missing glyphs. A fallback font (e.g. Noto) would fix this but adds bundle size. Revisit if real users need it (T4.3, or a validation warning in the editor).
- `\pdfgentounicode` stays inside `\ifPDFTeX`, so templates still compile on Overleaf (pdfLaTeX) for manual checks.
- The single `'` prints as a curly ’ on both sides (`'single'` → `’single’`). ATS parsers normalise apostrophes, so this is acceptable.

## ATS checkers (manual)

Upload a real resume, compiled by Tectonic, to 2–3 free ATS checkers and record whether name, email, phone, links and every section were detected. Candidates (availability changes): Jobscan, Resume Worded, Enhancv. T4.4 repeats this for every template in `docs/ats-results.md`.

Test resume: the author's real resume (21 bullets, 3 links) entered as JSON and rendered with `jake_ats`. `pdftotext` recovered all 77 visible fields with 0 ligature code points. It ran to 2 pages, because 19 of 21 bullets exceed `max_bullet_chars` (110). That is an F6 overflow case, not an engine problem.

| Checker | Date | Template | Score | Contact + links | Sections | Notes |
|---|---|---|---|---|---|---|
| Enhancv | 2026-10-24 | 1.1.0 | 85 (B+) | Detected ("contact info and links are present") | Detected; "Internships" flagged as non-standard | "Text is mostly well extracted." Risks: non-standard heading, irregular line breaks (contact line wrapped mid-list; long bullets wrap), missing explicit job title (content) |
| _pending_ | | 1.2.0 | | | | Re-upload after the fixes below. Locally, `pdftotext` on 1.2.0 shows 77 / 77 fields, the six standard headings, contact and links on two clean lines, A4 |

What changed because of it, in template **1.2.0**:
- Section heading `Internships` → **`Experience`**. The data key stays `internships`.
- Contact on line 1 and links on line 2, with an explicit break instead of an arbitrary wrap.
- Paper size US letter → **A4**, the standard in India.

Then, fitting the same real resume onto one A4 page, template **1.3.0**:
- `max_bullet_chars` 110 → **100**. A4 is 17 pt narrower than letter, and bullets of 103–110 chars still wrapped. The real resume fits one page once every bullet is ≤ ~100 chars.
- An entry with no dates (Positions of Responsibility) uses one row, `Role | Org`, instead of a role row with an empty date column plus an org row. That saved one line per position.
- Result: 1 page, A4, 81 / 81 fields recovered by `pdftotext`, 0 ligature code points.

Second Enhancv run (template 1.3.0, 2026-10-25): still 85. The earlier risks (heading, job title, keywords) were gone, and "Missing Keywords" was empty. New risks: no professional summary, and unlabelled or special-character contact details. Template **1.4.0**:
- New optional `summary` field in the resume schema (≤ 400 chars). It renders as a "Summary" section right under the header, and `layout.hidden = ["summary"]` hides it.
- Contact fields are labelled (`Phone:`, `Email:`, `GitHub:`, …). Each item sits in an `\mbox`, so a long links line wraps only between items, never between a label and its URL.
- To fit the summary on one page, the content dropped one bullet per project (its key number moved into a kept bullet) and one position of responsibility. Result: 1 page, 75 / 75 fields recovered, 0 ligature code points.

What did not change: keyword suggestions. The checker listed Python, SQL, Power BI and Leadership as both "missing" and "strong" keywords, so its keyword output is LLM noise and not a parsing signal. Keyword fit per job is Phase 2 (T5.1–T5.2). "Missing job title" is a content fix ("Founder's Office" → "Founder's Office Intern"), not a template fix.
