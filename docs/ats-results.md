# ATS results (T4.4)

Every ATS-safe template, checked two ways:

1. **Local parse check** (automated, repeatable): `uv run python -m scripts.ats_check`
   compiles `lalit.json` with the real compiler, extracts text with `pdftotext`, and checks
   that every contact field, section heading and bullet comes out intact and in order,
   with no ligature code points. Run it after any template change.
2. **Real ATS checkers** (manual): upload the PDF to 2–3 free checkers and record whether
   name, email, phone, links and every section were detected. Uploading puts your
   personal data on a third-party site, so use a copy with a throwaway email and phone
   if you prefer.

`campus_classic` is labelled "Not optimised" and is not checked: its tables are expected
to parse out of order.

## Local parse check

| Date | Template | Version | Fields extracted | Headings in order | Ligatures | Pages |
|---|---|---|---|---|---|---|
| 2026-10-30 | jake_ats | 1.4.0 | 29/29 | yes | 0 | 1 |
| 2026-10-30 | modern_ats | 1.0.0 | 29/29 | yes | 0 | 1 |

Fields = name, email, phone, location, 2 links, every internship and project title and
bullet, institution, degree, every skill.

## Real ATS checkers

Previous runs on `jake_ats` are in `docs/decisions/001-tex-engine.md` (Enhancv 85, B+;
contact, links and sections detected).

| Checker | Date | Template | Version | Score | Contact + links | Sections | Notes |
|---|---|---|---|---|---|---|---|
| Enhancv | 2026-10-25 | jake_ats | 1.3.0 | 85 | detected | detected | see 001-tex-engine.md |
| Enhancv | | jake_ats | 1.4.0 | | | | |
| Resume Worded | | jake_ats | 1.4.0 | | | | |
| Jobscan | | jake_ats | 1.4.0 | | | | |
| Enhancv | | modern_ats | 1.0.0 | | | | |
| Resume Worded | | modern_ats | 1.0.0 | | | | |
| Jobscan | | modern_ats | 1.0.0 | | | | |

✅ T4.4 is done when every row has all contact fields and all sections detected.
