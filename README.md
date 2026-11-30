# skills

## Résumé for /draft and /apply

Keep the résumé PDF at `.private/resume.pdf`. The `.private/` folder is gitignored, so the PDF, its text cache, and contact details never reach git.

To replace it, copy the new PDF over the old one:

```bash
cp ~/path/to/new-resume.pdf .private/resume.pdf
```

`scripts/resume.sh text` prints the résumé as plain text without contact lines, rebuilding the cache in `.private/resume.txt` whenever the PDF's contents change. `scripts/resume.sh pdf` prints the PDF's path for uploads. Both exit with code 3 and a `RESUME_UNAVAILABLE` message when the PDF is missing, and /draft keeps working without it. Text extraction needs `pdftotext` (`brew install poppler`).

## /hunt

`/hunt [save-only] <search>` finds Summer 2027 internships from Direct Consideration and the Simplify list, verifies each on the employer's site, saves rows to the Notion Applications tracker, and returns handoffs for a future agent. It never applies. Its private config, ledger, and run folders live in `.private/hunt/` (start from `scripts/hunt/config.example.json`). Tests: `python3 -m unittest discover -s scripts/hunt/tests`.
