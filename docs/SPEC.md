# Spec: Job Tracker

## Goal
A desktop app (Windows `.exe` and Linux) that anyone can point at their own database. It replaces a Google Sheet as the daily view, fills applications for review, writes cover letters under the user's rules, and keeps everything in SQL. The database is the only record; a sheet is imported once and then retired.

Every user's database has the same tables (the owner's layout). The app creates them in an empty database, upgrades its own older versions, and refuses any other database without changing it.

## Stack
| Part | Choice | Why |
|---|---|---|
| UI | PySide6 (Qt) desktop window, packaged with PyInstaller | Native app on both systems; editable grid with colored dropdowns |
| Database | SQLAlchemy and Alembic. Each user picks a SQLite file or a PostgreSQL database at first run | Same tables everywhere; versioned upgrades |
| Secrets | `keyring`: Windows Credential Manager, Secret Service on Linux | The user's own DB password and Claude API key, never in files |
| Form filling | Playwright driving installed Chrome with its own saved profile | Works on both systems; sign-ins persist after the user logs in once |
| Writing | `Writer` interface: the user's own Claude API key, or Claude Code (`claude -p`) if installed | No key ships with the app; without one, letters are off |
| PDF | ReportLab, real text, single column | ATS can read it |

Notes for the build:
- Chrome refuses automation on its default profile. Use a separate profile folder in the app's data directory.
- Call `claude -p` with `--output-format json --json-schema ...`, pass the prompt on stdin (avoids Windows quoting and length problems), and allow no tools. Do **not** pass `--bare`: it ignores the subscription login. Check `is_error` and that `structured_output` exists. Docs: https://code.claude.com/docs/en/headless
- Two machines with two SQLite files will drift apart. Don't sync a `.db` file through a cloud folder; it can corrupt. Move to PostgreSQL before using both machines daily.

## Data model (built, see `src/jobapp/models.py`)
- `applications`: the nine Tracking Template columns, plus typed salary/date fields, salary period, cleaned link and job key.
- `overnight_queue`: the seven Overnight Queue columns, plus cleaned link and job key.
- `status_history`: a row each time a status changes. The sheet has no history, so this starts at first import.
- `positionings`, `cover_letters`, `form_runs`: ready for milestones 3 and 4.
- View `tracking_template`: returns the sheet's columns, names and order.

Until the final import, the importer can be re-run: it updates changed rows, records status changes, and flags rows that left the sheet instead of deleting them.

## Milestones

### 1. Database and import: built
Tests pass and real data loads. Verify on the user's machine, then `git init` and commit.

### 2. Dashboard: built (Streamlit, replaced by 2b)
 `tracker.py`, `stats.py`, `boards.py`, `quality.py`, `colors.py`. Streamlit colors only read-only cells, so each dropdown has a color swatch beside it and the 35-day shading is on the Days column. The highlight means 35+ days with no response (the user's rule), not the sheet's date-only formula. Trial imports keep rows edited or added in the app.

**Tracker page**
- Editable grid in the sheet's column order, with status and rejection-reason dropdowns using the sheet's colors.
- Filters: status, date range, company/role search, job board, salary, hourly vs yearly.
- Highlight applications 35+ days old (the sheet's existing rule).
- "Add job" from a link, with a duplicate check by job key, then by company + role.

**Insights page**
- Tiles: total applied, last 7 days, response rate, interviews, awaiting reply.
- Applications per week.
- Outcomes by status, and interview rate by job board and by role family. Show the count beside every rate; with few interviews so far, most rates rest on small numbers.
- Age of pending applications in buckets, with a follow-up list.
- Salary ranges by role family. Yearly and hourly never share an axis.
- Data-quality list: import warnings to fix.

"Response" means Rejected, Interviewing, or either Offer status. Ghosted and Submitted - Pending Response are not responses.

Done when: an edit in the grid survives a restart, and tile totals match the imported counts.

**Switching from the sheet**, once the user is happy with the tracker page:
1. Build a file bridge for the overnight task, which can reach folders on the laptop but not the database. The app exports a CSV of all known jobs for its duplicate check, and reads new jobs from an inbox folder.
2. The user has Claude point the overnight task at those files, in the chat project where it was set up.
3. Export fresh CSVs, run the importer with `--final`, and compare counts. Do steps 2 and 3 on the same day, before the 2:59 AM run.
4. Keep the sheet untouched as an archive.

### 2b. Desktop app for any user
Replaces the Streamlit pages with a PySide6 window and makes the app usable by anyone with their own database.

1. **Database setup** (`schema.py`, `migrations/`): Alembic revisions. Empty database: create the tables. This app's tables from before 2b (no version recorded): check they match, record the baseline, then upgrade. Older version: upgrade, copying a SQLite file first as a backup. Newer version, or any other tables: refuse and change nothing.
2. **Connection** (`config.py`, `secrets.py`): first-run window for a SQLite file or PostgreSQL (host, port, database, user, password). "Test connection" must pass before "Connect". Settings without the password are saved in the user's config folder; the password goes to the keychain only if the user ticks "Remember". `DATABASE_URL` still overrides, for development and tests. An existing `data/jobapp.db` from before 2b is offered on first run and moved into the app's data folder.
3. **Per-user data in the database**: `profile`, `facts` and `stock_sentences` tables, so they travel with the database. Settings has editors for each, plus "Import from file" for the old YAML files.
4. **Claude API key**: entered by each user in Settings, saved to the keychain, never shown again, never written anywhere else. Letters stay off without a key or an installed Claude Code.
5. **Windows**: Tracker (grid, colored dropdowns, filters, Add job with duplicate check), Insights (same content as milestone 2), Import CSV (any CSV laid out like the Tracking Template; blank template provided; "last import" with confirmation), Settings. Letters and Forms are shown but disabled until milestones 3 and 4.
6. **Builds**: `packaging/jobtracker.spec`; GitHub Actions builds the Windows `.exe` and the Linux app on every PR and on version tags. Unsigned for now: Windows shows "unknown publisher" on first run.
7. Streamlit removed.

Done when: the Windows and Linux builds open, connect to a new SQLite file and to PostgreSQL, import a CSV, keep an edit after restart, show tile totals that match the import, and refuse a database with other tables without changing it.

### 3. Cover letters: built
**Built in milestone 3:**
- `letters` table (migration 0003): one per job, with its posting, angles and every version.
- `letters/claude.py`: an installed Claude Code first (the user's Claude plan, run with no tools in an empty folder), then the user's own API key; Settings > Letters can swap the order. JSON-schema replies; errors never include the key. Model chosen in Settings > Letters.
- `letters/writer.py`: angle and letter calls, each checked in code and sent back once on failure. Posting text is wrapped as data.
- `letters/posting.py`: fetch from Greenhouse, Lever and Ashby public job feeds, built only from the saved link. Workday and LinkedIn refused.
- `letters/service.py` and `desktop/letters_view.py`: the Letters page (Posting, Angle, Letter tabs), "Write cover letter" on tracker rows, live checks, questions that can become facts, versions, Approve to PDF in the folder set in Settings > Letters.
- Used sentences: the user's list plus each other letter's approved version, or its latest draft if none is approved. The letter being revised is left out.
- Real-posting check (2026-12-22, through Claude Code): five postings (healthcare, operations and three others) gave letters with no failed checks and no shared sentences.

Sources: two handoffs from the user, kept in `personal/` (gitignored): `cover-letter-parser.md` (chooses the stories, 13 real runs) and `cover-letter-editor.md` (writes and checks the letter, 12 real letters).

Flow: posting -> **angle** -> **letter** -> checks -> review -> PDF.

**Built and tested** in `src/jobapp/letters/`:
- `facts.py`: loads `personal/facts.yaml` (made-up examples in `examples/`), hides unconfirmed facts, and shows clinic or warehouse work only to matching jobs.
- `angle.py`: reads, writes and checks the angle format. Angles made in Claude can be pasted in.
- `check.py`: the letter checks.
- `pdf.py`: the PDF, with names that are safe on Windows.
- `prompts/`: both prompts, adapted from the handoffs. **Not run against real postings yet.**

**To build**
1. **Writer.** Call `claude -p` once for the angle and once for the letter, each with a JSON schema matching its prompt's output. Run the checks after each. On a failure, send the failures back once, then show the result with its problems.
2. **USED sentences.** Pass `stock_sentences()` plus every sentence of saved letters, to both the prompt and the check.
3. **Angle screen.** Edit any cell, change the Story picks, and type in MY CORRECTIONS. Any change offers "Rewrite letter".
4. **Letter screen.** Posting beside the letter, checks updating while the user types, the confirm list, questions with answer boxes, and "Revise with this note". Save every version.
5. **Answers are kept.** An answer to a question can be added to `facts.yaml` with one click, after the user sees the exact wording.
6. **Approve** makes the PDF.

**When a form asks for a cover letter** (milestone 4), run straight through without stopping at the angle. The user left corrections empty on every run so far, and reviews before submitting anyway. The result is always marked "Draft: review". If the letter needs a detail or fails a check, leave the box blank and mark the job "Needs you", with the draft saved in the app.

**Decisions made where the two handoffs or the project rules differed**
| Question | Decision |
|---|---|
| 6-8 requirements or 3-4 themes | 3-4 themes. The same call also returns contact, key terms and job type. |
| "About three paragraphs" or "four max" | Up to four, 250-350 words. |
| Only the six proof points, or other facts the user stated | Both. Proof points are preferred when they fit equally well. Some other stories were already in use. |
| Under 250 words | Ask for a detail. The handoff's checker failed short letters, which is what led to padding. |
| Any approved number anywhere | A number must belong to a story in that letter. |
| Healthcare company, non-clinical role | Counts as healthcare, so the clinic fact is available. It isn't required. |

Done when: five real postings of different kinds, including one healthcare and one operations role, give letters that pass every check and share no sentences.

### 4. Form filling: built (live check on each site pending)
**Built in milestone 4:**
- `forms/chrome.py`: the user's installed Chrome with the app's own empty profile (no sign-ins), started once and left open. The app connects, fills a tab, and disconnects.
- `forms/answers.py`: each question matched to the profile, a fixed rule or a letter; the never-fill list; self-ID saved answer, else decline, else flag; desired salary 40% up the posted range.
- `forms/page.py` + `guard.js`: finds fields (text, selects, searchable lists, radios, Yes/No buttons, uploads), fills, reads each back. While filling, every submit is cancelled; the one click function refuses submit-like controls; a test scans the code for submit calls and Enter.
- Sign-in, verification codes and visible CAPTCHAs mark the job "Needs you". Workday and LinkedIn are never opened.
- Cover letters: an approved letter is used; otherwise a draft is written and checked (Settings > Letters can turn this off), filled and marked "Draft: review".
- Forms page: queue and tracker jobs, a review table per fill, "I submitted this" (the only way a fill becomes a submitted application). "Fill application" on tracker rows.
- Migration 0004: form runs link a tracker job or queue item, the letter used, and when the user submitted.

- Start with Greenhouse, Lever and Ashby. They cover most of the overnight queue and have consistent forms.
- One adapter per site: find fields, map them to profile answers, fill, read back to confirm.
- Other sites: a generic adapter fills only fields it recognizes with confidence.
- **Cover letter found** (text box, or a file upload labelled as one): run milestone 3, fill the box or attach the PDF, mark it "Draft: review". This is the new behavior; the current overnight task leaves these blank.
- "Why this company" and similar questions stay blank and flagged.
- Review screen: every field with its value and source, blanks, flags. Leave the Chrome window open.
- "I submitted this" creates the tracker row and links the letter used.
- Save fixtures of each site's form HTML and test against those, not live postings.

Done when: a job from each of the three sites fills correctly on both machines and nothing can submit.

### 5. Take over from the overnight task
- The app runs the search, duplicate check and filling itself, on the same rules.
- Turn the overnight task off once the app has done a week of runs without missing jobs or filling duplicates.

Decided 2026-12-23:
- **Searches are the user's data**, saved in the database (`settings` table) and edited in Settings > Searches: a name, titles, places, words to leave out, days back. A new user starts with none.
- **Company boards** (`search/boards.py`): Google blocks automated searches and its search API takes no new users, so the app reads the public job lists of Greenhouse, Lever and Ashby companies directly. The watchlist is every board in the tracker and queue links, plus boards added by hand, from pasted links or from hiring.cafe. A board that no longer exists is reported, not an error.
- **Filter** (`search/filter.py`): a title phrase must appear as words; leave-out words (intern, director, principal) must not; the location must match one of the search's places, and US-only (a remote job tied to another country is dropped); posted within the window. Workday and LinkedIn links are dropped.
- **Duplicates**: same job key in the tracker or queue is skipped silently; same company and role with another link goes in the queue as "Skipped" with "possible duplicate" in the notes, as the overnight task does.
- **Queue rows** match the overnight task: type "Found by saved search", notes "<pay> (posting); <location>; source: <search name>."
- **Google stays manual**: a button per search opens its Google search in the user's own browser; a paste box takes the results page (or any text with links) and runs every Greenhouse, Lever and Ashby job link through the same filter and duplicate check. New boards join the watchlist.
- **hiring.cafe**: it has no API and the saved feed needs the user's account. Settings > hiring.cafe has the feed link and a "Sign in" button that opens a separate Chrome profile just for hiring.cafe, where the user signs in by hand. The app reads the feed with that session (never a password; never the form-filling profile). If hiring.cafe asks to sign in again, the search reports "Needs you".
- **When**: a Find jobs button, and once a day automatically while the app is open (first time it's open after 3 AM). A computer that is off or asleep can't run anything.
- **Pre-fill**: new jobs are filled straight away, one after another, each left in its own Chrome tab, up to a limit per run (Settings, default 15). The rest wait in the queue.
- `jobapp-search` runs the same search from the command line, for testing.

### 6. Both machines
- Move to PostgreSQL, copy the data, confirm row counts match.
- Until then, use the app on the laptop only.
- One-step launchers: `.desktop` on Linux, `.bat` on Windows.

## Decisions for the user
1. **Sharing data** (before 6): hosted PostgreSQL is recommended. It puts application history with a hosting company. The alternative is one machine hosting for the other, which only works while that machine is on.
2. **Greeting**: the saved letters use "Hello Hiring Manager,"; the newer ones use "Dear <Company> Hiring Team,". Set to the newer one for now.
3. **Open questions in `personal/facts.yaml`**: each has a `question`.
4. **Desired salary**: decided 2026-12-23: 40% of the way up the posted range.

## Known data issues at first import
Run the importer to list them with row numbers; the Insights page's data-quality list shows what is still unfixed. Rows that share a link are kept: they mirror the sheet. Specific rows are noted in `personal/notes.md`.

PostgreSQL support is written through SQLAlchemy but has only been run on SQLite so far.
