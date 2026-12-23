# Job Tracker

A desktop app for tracking job applications. You point it at your own database: a file on your
computer (SQLite) or a PostgreSQL server. Every Job Tracker database has the same tables, so you
can move between machines or share one PostgreSQL database between them.

## Install
Download the build for your system from the repository's Releases page (Windows `.exe` or
Linux), unzip it, and run `JobTracker`. The Windows build isn't code-signed yet, so the first
time Windows warns about an unknown publisher: choose "More info", then "Run anyway".

On Linux, Qt needs one system library that many desktops don't include. If the app says
"xcb-cursor0 or libxcb-cursor0 is needed", install it (Ubuntu, Mint, Debian):
`sudo apt install libxcb-cursor0`

On first run the app asks where your database is:
- **A file on this computer**: pick a new or existing file. A new one gets its tables created.
- **A PostgreSQL server**: host, port, database, user and password. Tick "Remember" to keep the
  password in your system keychain; otherwise you're asked each time.

The app refuses a database that holds other tables, so it can't damage anything else.

## Your data and secrets
- Your applications, profile, facts and used sentences live in your database.
- Your database password and your Claude API key are kept only in your system keychain
  (Windows Credential Manager, or the Secret Service keyring on Linux). They are never written to
  a file, your database or a log, and no key ships with the app. Cover letters (coming) need
  your own Claude API key or an installed Claude Code.

## Cover letters
Right-click a job in the Tracker and choose **Write cover letter**, or use **New letter** on the
Letters page.
1. **Posting:** paste the text, or **Fetch from link** for Greenhouse, Lever and Ashby jobs.
2. **Angle:** Claude picks two stories from your facts. Edit anything, then write the letter.
3. **Letter:** checks run as you type. Answer questions (and add answers to your facts),
   revise with a note, then **Approve and make PDF**.

Letters use only facts marked `ok` in Settings > Facts. You need your own Claude API key
(Settings > Claude API key) or an installed, signed-in Claude Code. PDFs go to the folder in
Settings > Letters, signed with the name in your profile.

## Filling application forms
Right-click a job in the Tracker and choose **Fill application**, or use **Add job to fill** on
the Forms page. Job Tracker opens the form in its own Chrome window (your installed Google
Chrome with a separate, empty profile), fills what your profile answers, and leaves the window
open. The Forms page lists every field, its answer and where it came from; questions only you
can answer are flagged. Check everything in Chrome and submit it yourself, then click
**I submitted this** to record it in the tracker. The app never submits, signs in, or ticks
consent boxes, and it doesn't open Workday or LinkedIn applications.

Fill in **Settings > Profile** first, including your resume file, education, and any
self-identification answers you want used (blank ones become "decline" where offered).

## Import from a spreadsheet
Toolbar > Import CSV. The CSV needs the Tracking Template columns; "Save a blank template"
gives you one. Re-running an import updates rows, keeps anything you've edited in the app, and
flags rows that left the sheet. Tick "last import" once you've switched over: after that the
database is the only record and imports are refused.

## Develop
1. Install [uv](https://docs.astral.sh/uv/) and Git, then open a terminal in this folder.
2. `uv sync`
3. `uv run jobapp` starts the app; `uv run pytest` runs the tests.
4. `uv run pyinstaller packaging/jobtracker.spec --noconfirm` builds the app into `dist/`.
   GitHub Actions builds Windows and Linux on every pull request.

Set `DATABASE_URL` to skip the connection window while developing, for example
`sqlite:///scratch.db`.

Work on a branch and open a pull request; `main` only changes through reviewed PRs.

## Personal files (owner's machine)
This repository is public. Anything personal stays gitignored:

| Path | What | Start from |
|---|---|---|
| `config/profile.local.yaml` | name, contact details, form answers (importable in Settings) | `config/profile.example.yaml` |
| `personal/facts.yaml` | facts letters may use (importable in Settings) | `examples/facts.yaml` (made up) |
| `personal/stock_sentences.yaml` | sentences already used in letters | `examples/stock_sentences.yaml` |
| `personal/*.md` | cover letter handoffs and notes | - |
| `data/` | sheet exports | - |

Tests run on the made-up examples. Tests that check the owner's real handoffs live in
`tests/test_personal_letters.py` and are skipped when `personal/` isn't there.
