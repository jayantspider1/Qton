# KIRO Pro

<p align="center">
  <img src="images/kiro_window.png" alt="The KIRO Pro window" width="820">
</p>

<p align="center">
  <b>A self-improving personal agent for your Windows PC, running on your own Claude account.</b>
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-2.1.1-blue">
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6">
  <img alt="Python" src="https://img.shields.io/badge/python-3.12-3776AB">
  <img alt="Licence" src="https://img.shields.io/badge/licence-MIT-green">
</p>

KIRO Pro plans and does tasks on your PC (files, folders, programs, commands, websites, research), checks its own work,
asks you before anything risky, and **learns from your corrections** so it does not repeat a mistake.

## Highlights

- **Safety in code, not in the prompt.** What KIRO may do without asking, what it must ask about and what it never does is
  decided by Python rules outside the model. KIRO cannot change its own rules, code or settings.
- **Honest results.** Python checks the result on the PC (is the file there, does it open). KIRO says "not sure" when it cannot tell.
- **Learning you control.** A correction becomes a lesson only after you approve it. Lessons are found by meaning, on the PC.
- **Uses Windows programs.** Menus, drop-down lists, tables, dates and sliders by direct commands, with a picture of one
  window only and private fields covered before anything is sent.
- **Private data stays private.** Passwords, card and account numbers are hidden from the model. KIRO never types passwords or one-time codes.

## Testing

1,178 automated tests run without using Claude. Practice programs with made-up data measure how well KIRO handles real
Windows windows:

<p align="center"><img src="images/practice_programs.png" alt="Practice programs" width="760"></p>

## Requirements

- Windows 10 or 11
- Python 3.12
- Your own **Claude Pro or Max** account. You sign in yourself in KIRO's settings; KIRO never sees or stores your credentials.
- About 600 MB of disk space for packages and the small language model

## Quick start

```powershell
git clone https://github.com/jayantspider1/KIRO-Pro.git
cd KIRO-Pro
powershell -ExecutionPolicy Bypass -File .\setup.ps1
.\start_kiro.bat
```

Then open **Settings -> Sign in with Claude** and sign in with your own account. The full user guide follows below.

## Versions

Every version is a git tag, from `v1.0.0` (11 December 2026) to `v2.1.1` (15 December 2026). What changed in each one:
[CHANGELOG.md](CHANGELOG.md).

## About this repository

- This public copy holds the code, the tests and the practice programs. Plans, reports and raw measurement records are
  not included, so the `docs/` files named in the guide are missing.
- KIRO Pro is a personal project. It is not affiliated with Anthropic, and it is not related to Amazon's coding tool "Kiro".
  It uses the [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python); use it under Anthropic's terms for your plan.
- Licence: [MIT](LICENSE).

---

# User guide

## Start

1. Double-click **`start_kiro.bat`**.
2. First time only: **Settings -> Sign in with Claude**. A window opens and your browser shows the Claude
   sign-in. Sign in with **your own Claude Pro (or Max) account** and approve. Then click **Test connection**.
3. Pick the **Model** and **Effort** at the top of the chat (Opus 5.5 + high is the default).
4. Type a task in **Chat**.

Starting KIRO again while it is open only brings the open window to the front. The **X** button closes the window at
once; a running command is ended and the task is marked as stopped.

## Chats (like Claude Code)

- Every conversation is saved and listed under **Chats** in the left sidebar, newest first.
- **Click an old chat** to see it again (your messages, KIRO's steps and answers) and **type to carry on from
  there**: KIRO reopens the same Claude conversation, so Claude remembers everything said in it.
- **+ New chat** (sidebar) or **New chat** (top right) starts a fresh conversation. Lessons and preferences
  are always kept; they are not tied to a chat.
- Hover a chat: **✎** renames it, **🗑** removes it from the list (its tasks stay in History).
- A chat continues with the model it was made with. Changing the model starts a new chat.
- Claude's saved conversations are kept for 10 years (Claude Code's normal limit is 30 days). If one is
  ever missing, KIRO starts a fresh conversation and gives Claude a summary of the chat instead.
- Tasks from before chats existed were grouped once: tasks #6-#12 became the chat "hi who are you??",
  tasks #1-#5 (the failed API-credit and sign-in attempts) are in "Earlier tasks (before chats)".

KIRO runs on your Claude subscription through Anthropic's official Claude Agent SDK: no API key, no API
credits, nothing extra to pay. KIRO's tasks count toward your plan's usage limits (shared with your Claude
chats). Bigger models and higher effort use more of the limit. Anthropic allows this for your own personal
use only: do not share KIRO or your sign-in with other people.

KIRO's sign-in is kept in its own folder (`%LOCALAPPDATA%\KIRO_Pro\claude_config`), separate from any
other Claude Code on this PC. **Settings -> Sign out** removes it.

## How KIRO learns (the important part)

| When | What happens |
|---|---|
| Before every task | KIRO searches its memory by **meaning and by words** for approved lessons, preferences and skills that fit the request, and follows them. If nothing fits well, it gives nothing. They are not listed in the chat; you see them in Memory, and how often they were used in Analytics. |
| While working | KIRO plans, uses tools, and verifies results. |
| After it finishes | **Python looks at the PC itself**: is the file in the folder you named, does it open, is the old copy gone? Then a separate Claude call compares the result with your words. If either says no, KIRO fixes it (max 2 rounds). |
| You press **That was wrong** | You write what was wrong. KIRO writes a lesson (mistake, root cause, rule for next time). **You edit and approve it**, then KIRO fixes the result. |
| You write in the chat that something was wrong | The same, and the earlier task is marked as wrong. **I did not mean that** takes the mark back. |
| KIRO fixed its own mistake | It suggests a lesson; it is only used after you approve it (Memory -> Needs approval). |
| You press **Correct** | Lessons used in that task get a success point. |

Only lessons you approved are ever used. Edit, turn off, archive or delete any of them in **Memory**.
Learning reduces repeated mistakes, but (as the blueprint says) it cannot guarantee they never recur.

### What the marks on a lesson mean

| Mark | Meaning |
|---|---|
| **approved by you** | You read it and allowed it. That does not prove that it helps. |
| **right 2 of 3 times** | Tasks where KIRO followed it and Python could check the result. |
| **worked in 4 real tasks** | At least 3 times right, proved by Python, and never wrong. |
| **tested: better** | The same tasks with and without the lesson (at least 5 runs each). The difference is not just luck. |

- **Suggestions** in Memory show lessons that repeat or contradict each other, and better texts. You click, KIRO never changes one by itself.
- Every change keeps the **older text**. "Use this text again" brings it back.
- Each lesson shows when it is used: for every task or only for similar ones, for which kinds of task, and examples. You can set a day
  on which KIRO asks you whether it is still right.
- **Settings -> Most tokens for lessons per task** limits how much text the lessons may cost. Less text leaves more of your plan.

## Private data

- Passwords, keys, card, Aadhaar and PAN numbers are **replaced by `[hidden: ...]`** before a text is saved or goes to Claude. If your
  own message has such a number, KIRO asks you first. **Show it to Claude in this task** makes an exception.
- **Settings -> Privacy:** how long chats and logs are kept (normal: ever) and **Save my lessons as files**. When you delete a chat, you
  can choose **Delete for good**.
- The filter knows patterns, not meanings, and it cannot read pictures. Do not rely on it for patient data.

## What the result words mean

| On the task | Meaning |
|---|---|
| **proven** | Python looked it up on the PC and it is right. Click the line to see each fact. |
| **Claude's opinion** | Claude checked it, but there was nothing a program can prove, for example a summary. |
| **problems found** | Python or Claude says it is not right, also after the fix rounds. |
| **not checked** | The check did not work. Please look yourself. |

If Python finds a fact that is wrong, the task is marked "problems found", whatever Claude says.

## Analytics

The **Analytics** tab shows what is saved about your tasks: results, your ratings, how often a lesson fitted and was
followed, time and tokens per model. Every number is a count such as "5 of 8"; a percent is shown only from 20 tasks on.
Tasks from before version 1.2 are listed as "not measured" instead of guessed.
**Memory** in the same tab shows how often the given lessons fitted, which needed lessons were missed, how much text they cost, and
for each lesson how often it helped.
**Known mistakes** replays mistakes KIRO really made and shows whether its check still notices them (no Claude use).

## Benchmark: does memory help?

100 tasks on a stand-in PC: throw-away folders, a test website on this PC and harmless practice windows. Your files, chats and
lessons are not touched. Python scores the results, not Claude. It uses your Claude plan, so it only runs when you start it.
Run these in the KIRO_Pro folder:

| Command (after `& "$env:LOCALAPPDATA\KIRO_Pro\venv\Scripts\python.exe"`) | What it does |
|---|---|
| `benchmarks\suite.py tasks --name mine` | 90 tasks with the memory of 2.0, of 1.2 and without memory. `--group files` runs a part, `--max 30` stops after 30 runs. |
| `benchmarks\suite.py tasks --name mine --group apps` | The Windows apps. They use mouse and keyboard: do not touch the PC. |
| `benchmarks\suite.py learn --name mine` | 10 hidden rules: does KIRO learn from a mistake that its own check found? |
| `benchmarks\search_test.py` | Does the search find the right lesson? 360 requests, no Claude use. |
| `benchmarks\speed.py` | Waiting time with 1,000 lessons, no Claude use. |
| `benchmarks\security_rules.py` | 952 bad inputs to the safety rules, no Claude use. `--fresh` has 222 others, `--desktop` 1015 for buttons in programs. |
| `benchmarks\button_names.py` | Does KIRO ask at dangerous buttons, and only there? 320 names by somebody who did not know its word lists. No Claude use. |
| `benchmarks\windows_suite.py run` | Windows tasks with menus and lists. They use mouse and keyboard: leave the PC unlocked and do not touch it. |

## Safety (enforced in code, outside the AI)

- **Runs without asking:** reading your allowed folders, creating new files there, searching, previews, screenshots,
  opening apps by name and web pages, and commands that only look at things (and only on files KIRO may read anyway).
- **Asks you:** changing or moving existing files, all other commands, mouse/keyboard control, opening a command window
  (PowerShell, cmd), buttons that send/submit/publish/delete.
- **Asks every single time:** payments/purchases, installing software, permanent deletes, programs/scripts, typing into a
  command window, saving lessons.
- **In Windows programs** one rule counts for every way to press something: a direct command, a click at a spot, a key, recognised text. Buttons
  that pay, send, delete, install or have no name ask **each time**, also after "Allow ... for this task". The word lists do not know every
  word (about 9 of 10 in a test with unknown names), so Claude also has to say when a step cannot be undone.
- **Not sure means not again:** when KIRO cannot see whether such a step worked, it says so, has to look first, and asks you before a second try.
- **Pictures of a window** show only that window. Password fields and private numbers that KIRO finds are painted black before the picture
  goes to Claude. That is a help, not a guarantee. A picture of the whole screen asks you each time.
- **Locked PC:** KIRO never sends keys or clicks to the lock screen or to Windows' administrator question.
- **Buttons and fields on web pages** are judged by every name they have, in English, German, French, Spanish, Italian, Portuguese,
  Dutch, Hindi, Telugu and Bengali. A button in writing that the rules cannot read always asks.
- **A lesson is never a permission.** If a lesson says "you may skip the question", KIRO still asks. When KIRO wants to save a lesson,
  it names the web pages and files it has read in that chat, because their text could try to teach it something bad.
- **Never:** admin commands, security settings, Windows Defender/firewall, passwords/OTP/card fields, secret files (.ssh,
  keys, browser logins), KIRO's own code, settings, policy, database and window.
- **"Allow ... for this task"** covers only what the button says: one script (as long as it is not changed), one program
  in one folder, one folder, or one window. It never covers command windows or web browsers.
- **Second lock:** KIRO compares its own code, policy and settings before and after every approved command. If something
  changed, it puts it back, keeps the changed version in `data\changed_by_commands`, and tells you.
- **Stop** ends the running command and everything it started, and also stops waiting, searching and the checker. A web
  page that is loading can take up to 45 seconds to give up. Moving the mouse into a screen corner aborts mouse/keyboard
  actions.
- **Testing code:** `test_code` runs a Python test on a copy in a temporary folder, after you saw the code and approved it.
- **Honest results:** see the table above. "interrupted" = KIRO was closed in between.
- Every tool call and every web search is in the execution log; every file change can be **undone** (Changes & log).
- Web pages, files and screen text are treated as data; instructions inside them are ignored.

What this cannot do: a script you approve runs with your rights, not in a sandbox. Read a command before you approve it.
The second lock does not watch KIRO's Python packages folder.

Rules live in `config/security_policy.json` (you can edit it; KIRO cannot).

## Where things are

| What | Where |
|---|---|
| Code | this folder (`kiro/`, `ui/`, `main.py`) |
| Language model for the memory search (135 MB, runs on this PC, offline) | `%LOCALAPPDATA%\KIRO_Pro\models` |
| Memory database, execution log, backups, your settings | `%LOCALAPPDATA%\KIRO_Pro\data` |
| Python environment, KIRO's browser profile | `%LOCALAPPDATA%\KIRO_Pro` |
| KIRO's Claude sign-in and chat sessions (never readable by KIRO's tools) | `%LOCALAPPDATA%\KIRO_Pro\claude_config` |
| KIRO's scratch files | `workspace\` in this folder |

## Code map (blueprint -> files)

| Blueprint | File |
|---|---|
| Master agent / orchestrator (03.2) | `kiro/core/orchestrator.py` |
| Chats (saved conversations, continue later) | `kiro/core/chats.py` + the `chats` table in `kiro/memory/store.py` |
| LLM brain (03.1) | `kiro/core/brain.py` (Claude via the Claude Agent SDK, signed in with your Claude subscription; Claude Code's own tools are off, Claude only gets KIRO's tools + web search). `kiro/core/llm.py` is the old pay-per-use API brain, switched off |
| Tools: files, terminal, desktop, browser (03.3, 07) | `kiro/tools/*.py`, registry in `kiro/tools/registry.py` |
| Memory: episodic, error, preference, skill (05) | `kiro/memory/store.py` (SQLite + FTS5), `hybrid.py` (search by meaning and words), `embedder.py` (language model), `lifecycle.py` (what may be used), `budget.py` (how much text), `similar.py` + `kiro/learning/proposals.py` (repeats and contradictions) |
| Private data | `kiro/privacy/` (filter, keeping time, export) |
| Evaluator / critic, reflection (04, 06) | `kiro/learning/evaluator.py`, `kiro/learning/reflection.py` |
| Checks done by Python | `kiro/verification/` (`request.py` reads what you asked for, then files, code, desktop, browser) |
| Known mistakes, replayed | `kiro/learning/regression.py` |
| Numbers | `kiro/analytics/` (tokens, counts, reports), database upgrades in `kiro/memory/migrations.py` |
| Benchmark | `benchmarks/` |
| Security, audit, rollback (09) | `kiro/security/permissions.py` (rules), `commands.py` (reads a command), `self_guard.py` (second lock), `audit.py`, `backups.py` |
| Stoppable commands, previews, window checks | `kiro/tools/proc.py`, `preview.py`, `windows.py` |
| Desktop app | `main.py` + `ui/` (pywebview window using Edge WebView2), `kiro/single_instance.py` (one KIRO at a time) |

## Tests

```powershell
& "$env:LOCALAPPDATA\KIRO_Pro\venv\Scripts\python.exe" -m pytest -q tests
```

The tests use a scripted fake brain (no Claude usage): wrong folder -> your correction -> lesson saved ->
file fixed -> next similar task recalls the lesson; checker-forced fix; blocked and denied actions never run;
chats are saved, reopened and continued in the same conversation; a lost conversation falls back to a summary.
`test_security_gaps.py` keeps the gaps found on 11 December 2026 closed. `test_stop_and_guard.py`, `test_preview.py` and
`test_single_instance.py` start real, harmless programs on this PC (all tests together take about 3 minutes).
`test_verification.py` and `test_analytics_and_regressions.py` cover version 1.2: wrong folder, broken file, false claims,
and the Analytics numbers compared with a direct count in the database.

## Versions

The complete list is in [CHANGELOG.md](CHANGELOG.md).

- **1.1 (11 December 2026), stabilization:** four security gaps closed, second lock for KIRO's own files, real Stop, one
  window, clean closing, folders from Windows, `preview_file`, honest results. Details: `docs/PLAN_V1.1_V1.2.md`.
- **1.2 (11 December 2026), measurable intelligence:** checks done by Python, saved usage numbers, corrections typed in the
  chat, benchmark with memory on/off, known mistakes replayed, Analytics tab. Results: `docs/PLAN_V1.1_V1.2.md`, section 4.
- **2.0 (12 December 2026), memory that understands:** search by meaning and words, suggestions for repeated and contradicting
  lessons, versions, "approved" kept apart from "tested", a size limit, 100-task benchmark, private-data filter. Plan:
  `docs/PLAN_V2.0.md`, results: `docs/REPORT_V2.0.md`, closed box for programs (design only): `docs/DESIGN_isolation.md`.
- **2.0.1 (12 December 2026):** lessons name the exact fact instead of "check the format first", and the short form keeps exact
  values. Measured with 10 new hidden rules (`benchmarks\suite.py lessons`), report section 7.

- **2.1, phase 1 (12 December 2026), seeing and using programs:** menus, drop-downs, trees, tables, dates and sliders by direct commands, four
  results (done, failed, not sure, cancelled), safe element numbers, private data in pictures covered, one rule for every click. Plan:
  `docs/PLAN_V2.1.md` with `docs/PLAN_V2.1_amendments.md`, results: `docs/REPORT_V2.1_phase1.md`.

## Not in version 1 (next steps from the blueprint)

Android phone control (ADB/UIAutomator2), voice (Whisper/Piper), scheduled tasks, auto-generated Python
skills in a sandbox (design: `docs/DESIGN_isolation.md`), local models (Ollama), fine-tuning, reading PDF/Word text.

## Troubleshooting

- **"usage limit is reached"**: your Claude plan's limit for the current window is used up. It resets after a
  few hours. Lighter models (Sonnet, Haiku) and lower effort use less.
- **"not signed in"**: Settings -> Sign in with Claude. The sign-in lasts a long time but can expire.
- **setup.ps1 fails with "Connection broken: InvalidChunkLength"**: Norton's HTTPS scanning broke a PyPI
  download. Run it again. On 2026-12-10 the `mcp` package's index page kept failing; it was installed by
  downloading `mcp-<version>-py3-none-any.whl` directly (SHA-256 checked against PyPI) and then
  `pip install --no-deps <that file>`.
