# Job application app

## Start
1. Install [uv](https://docs.astral.sh/uv/) and Git, then open a terminal in this folder.
2. `uv sync`, then set up your own files (see "Personal files" below).
3. `uv run jobapp-import data/tracking_template.csv data/overnight_queue.csv`
4. `uv run jobapp` opens the dashboard in your browser.
5. Open this folder in Claude Code and paste the text of `docs/KICKOFF.md`.

To refresh the data before you switch over, open each sheet tab, choose File > Download > CSV, and run step 3 on the new files. For the last import, add `--final`: the database becomes the only record and later imports are refused.

## Personal files
This repository is public. Everything personal stays on your machine, gitignored:

| Path | What | Start from |
|---|---|---|
| `config/profile.local.yaml` | name, contact details, form answers | `config/profile.example.yaml` |
| `personal/facts.yaml` | the only facts letters may use | `examples/facts.yaml` (made up) |
| `personal/stock_sentences.yaml` | sentences already used in letters | `examples/stock_sentences.yaml` |
| `personal/*.md` | cover letter handoffs and notes | - |
| `data/` | sheet exports and the SQLite database | - |

The app never falls back to the examples: without `personal/facts.yaml` it stops and says so.
Copy these to the Windows PC by hand, and set `resume_path.windows` there.

Tests run on the made-up examples. Tests that check your real handoffs live in
`tests/test_personal_letters.py` and are skipped when `personal/` isn't there.
