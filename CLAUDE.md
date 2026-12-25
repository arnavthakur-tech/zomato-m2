# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Automates a monthly report on Google Play Store reviews of the Zomato app, for Zomato's leadership team. The owner is a product manager who currently builds the review CSV and the report by hand.

`problem-statement.md` is the source of truth for scope, constraints, success measures and open questions. Items marked *(to confirm)* there are assumptions; don't treat them as requirements.

## Status (26/12/2026)

Collecting reviews, sorting them into themes and calculating the figures work. The `zomato-review-report` skill runs the whole process for any period, from fetching reviews to publishing a private Claude artifact. It has been run end to end for March 2026 and for September to November 2026. There are no automated tests.

Reports so far, all private when created:

- March 2026: https://claude.ai/artifact/HjxhxMvTxpymKoBA5YdGdJ
- September to November 2026: https://claude.ai/artifact/P8CJG1zWgVQpfoJCkFw7nn
- November 2026, made before the skill: https://claude.ai/artifact/CuPaBciohnXLVWpGds8fXq (web page, the layout the skill uses). An older version is at https://claude.ai/artifact/AmNzqKKp31Y2hLDfxyfXY8 (Data type).

Main files:

- `.claude/agents/zomato-pm.md`: the `zomato-pm` agent, which creates reports and drafts emails with the two skills. It can't ask the user questions when called from another chat, so ask any it returns and continue it with the answers.
- `.claude/skills/zomato-review-report/`: use this to create a report. Its `scripts/report.py` imports `fetch_reviews.py`, `themes.py` and `report_data.py`, so changes to those affect it. Each report is saved in `report/<period>/`.
- `email-draft` skill: drafts emails in the owner's style. It is global (`~/.claude/skills/email-draft/`), so it isn't part of this project's files. Emails are only ever saved as Gmail drafts: the owner sends them, and a hook in the owner's global settings blocks sending.
- `themes.py`: the fixed theme rules. Changing a rule breaks comparison with earlier months.
- `report_data.py`: writes totals only (no review text) to `report/YYYY-MM/`.
- `report/index.html` and `report/app/index.html`: the two November 2026 pages, kept for reference. For new reports, change the skill's `assets/template.html` instead.

## Commands (PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python fetch_reviews.py                          # last complete month, English
.venv\Scripts\python fetch_reviews.py --month 2026-11 --lang hi
.venv\Scripts\python report_data.py data\zomato_reviews_2026-11_en.csv
```

Output goes to `data/zomato_reviews_YYYY-MM_<lang>.csv`. Dates are in Indian time, and reviewer names are left out on purpose.

## Requirements that shape the design

- Personal information in reviews must not appear in the report.
- Theme definitions must stay the same each month so trends are comparable.
- Every finding must be traceable to its source reviews.
- The report must be short and easy for senior leaders to scan.

## Proposed approach (not yet approved by the owner)

Collect → clean → analyse → draft report → PM review → send.

- Scripts do all counting and trend calculations. Claude only sorts comments into fixed themes and drafts the summary.
- The PM approves each report before it is sent.
- Check that Zomato allows review text to be processed by an AI tool before sending it real data.

## Review data source

- In use now: `google-play-scraper`, an unofficial open source library that reads the public listing. It needs no Play Console access, but can break if Google changes the page.
- Preferred for the long term: Play Console's monthly CSVs in Google Cloud Storage, at `gs://[developer_bucket_id]/reviews/reviews_[package_name]_YYYYMM.csv`. Access needs the "View app information" permission set to Global. The files are UTF-16, so set the encoding when reading them.
- The Play Developer reviews API only returns reviews created or changed in the last week, and only those with comments, so a monthly API pull would miss most of the month.
- Whether the owner has Play Console access is not yet confirmed.
