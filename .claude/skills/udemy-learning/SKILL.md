---
name: udemy-learning
description: "Manual skill: Udemy course downloader and quiz player. Logs in to Udemy (or Udemy Business), fetches a course (transcripts, quizzes, practice exams, attachments) into SQLite + clean JSON, exports Markdown for NotebookLM, shows stats, and opens a browser quiz player for the downloaded quizzes. Keywords: udemy, tải khóa udemy, fetch course, transcript, quiz, practice exam, làm quiz, NotebookLM export."
disable-model-invocation: true
argument-hint: "login | fetch [<url|slug|id>] | import <folder> | clean <course> | export notebooklm <course> | stats | quiz"
---

CLI: `python "<skill-dir>/udemy.py" <command>`, where `<skill-dir>` is the folder holding this SKILL.md. `udemy.py <command> --help` is the source of truth for arguments.

**Work folder:** run every command from the user's work folder (the current directory). `data/` (downloads, `learning.db`, clean dataset, exports) and `config.local.yaml` (the Udemy token) live there, never in the skill folder. Defaults come from `<skill-dir>/config.yaml`; a `config.yaml` in the work folder overrides them.

**Setup, once:** `pip install -r "<skill-dir>/requirements.txt"` (PyYAML, curl_cffi; Playwright only for `login`, using the installed Chrome or Edge).

Map the user's argument to one command, run it, and report the output in the user's language.

## login

`udemy.py login` opens a real Chrome/Edge window and waits up to 10 minutes. Tell the user before running it: a browser window will open, sign in to Udemy there yourself; the token is saved automatically to `config.local.yaml` in the work folder. For Udemy Business, `config.local.yaml` must first hold `udemy: base_url: https://<company>.udemy.com` (template: `<skill-dir>/config.local.example.yaml`). Run it in the foreground with a 600000 ms timeout. Done when it prints that the token was saved.

## fetch

1. No course given: run `udemy.py fetch`, show the enrolled-course list, ask which one.
2. Run `udemy.py fetch <course> [--lang ...]`. It downloads only the requested languages into `data/input/<slug>/<locale>/` (one `_manifest.json` per locale folder), then imports each. Default language is `en`; pass `--lang en,vi` or `--lang all` only when the user asks. It also saves the course's quizzes and practice exams to `data/input/<slug>/quizzes/` (raw questions, one file per quiz, index `_quizzes.json`) and lecture attachments to `data/input/<slug>/materials/` (`_materials.json`; external links are recorded, never opened).
3. Done when the import line prints. Report counts, the quiz/question/attachment counts, plus `skipped` reasons from each locale's manifest when any lectures were skipped.
4. On "Token Udemy hết hạn" → run the **login** step, then retry fetch once. On "Bị chặn ... Cloudflare" → report it; retrying immediately rarely helps.

## import

`udemy.py import <folder>`: a course folder (all locales) or one locale folder. Registers files, then writes the Clean Dataset (`data/clean/<course>/<language>/*.json`: sentences with timestamps + paragraphs). Re-importing is safe: unchanged files (same SHA-256) are skipped; changed files are re-cleaned.

## clean

`udemy.py clean <course> [--force]`: re-clean a course (`<course>` = slug). `--force` re-cleans everything, e.g. after changing `clean.*` settings.

## export notebooklm

`udemy.py export notebooklm <course> [--by chapter|course|lesson] [--lang en]`, no AI. Writes Markdown + `index.md` to `data/export/notebooklm/<course>/<lang>/`. Default one file per chapter (fits NotebookLM's 50-source free tier). Tell the user the folder path and to upload the `.md` files themselves; relay any source-limit warnings.

## stats

`udemy.py stats`.

## quiz

Open `<skill-dir>/quiz.html` in the default browser (Windows: `start "" "<skill-dir>\quiz.html"`; macOS: `open`; Linux: `xdg-open`). Tell the user to click "Chọn thư mục quizzes" and pick `data/input/<slug>/quizzes` in the work folder (run **fetch** first if it does not exist). Two modes: practice (answer and explanation shown per question) and exam (practice exams scored at the end, with timer, flags and per-domain stats). Everything runs in the browser; nothing is sent anywhere.

## Token secrecy

The Udemy access_token in `config.local.yaml` (or env `UDEMY_ACCESS_TOKEN`) grants full account access. Keep it out of the conversation: leave `config.local.yaml` unread and unprinted, and pass it to nothing but `udemy.py`.
