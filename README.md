# KIRO Pro

A self-improving personal agent for your Windows PC. It plans and does tasks (files, folders, apps,
commands, websites, research), checks its own work, asks you before anything risky, and **learns from
your corrections** so it does not repeat a mistake.

Built from `self_improving_agent_blueprint.pdf` (sections 01-11), version 1 scope: core loop + Windows PC
control + learning engine + security layer + desktop window. Android, voice and fine-tuning come later.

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
| Before every task | KIRO searches its memory for verified lessons, preferences and skills that match the request, and follows them. You see them as purple chips on the task. |
| While working | KIRO plans, uses tools, and verifies results (does the file really exist in that folder?). |
| After it finishes | A separate **checker** compares the result with your exact words. If it does not match, KIRO fixes it (max 2 rounds). |
| You press **That was wrong** | You write what was wrong. KIRO writes a lesson (mistake, root cause, rule for next time). **You edit and approve it**, then KIRO fixes the result. |
| KIRO fixed its own mistake | It suggests a lesson; it is only used after you approve it (Memory -> Needs approval). |
| You press **Correct** | Lessons used in that task get a success point. |

Only lessons you approved are ever used. Edit, turn off or delete any of them in **Memory**.
Learning reduces repeated mistakes a lot, but (as the blueprint says) it cannot guarantee they never recur.

## Safety (enforced in code, outside the AI)

- **Runs without asking:** reading your allowed folders, creating new files there, searching, previews, screenshots,
  opening apps by name and web pages, and commands that only look at things (and only on files KIRO may read anyway).
- **Asks you:** changing or moving existing files, all other commands, mouse/keyboard control, opening a command window
  (PowerShell, cmd), buttons that send/submit/publish/delete.
- **Asks every single time:** payments/purchases, installing software, permanent deletes, programs/scripts, typing into a
  command window, saving lessons.
- **Never:** admin commands, security settings, Windows Defender/firewall, passwords/OTP/card fields, secret files (.ssh,
  keys, browser logins), KIRO's own code, settings, policy, database and window.
- **"Allow ... for this task"** covers only what the button says: one script (as long as it is not changed), one program
  in one folder, one folder, or one window. It never covers command windows or web browsers.
- **Second lock:** KIRO compares its own code, policy and settings before and after every approved command. If something
  changed, it puts it back, keeps the changed version in `data\changed_by_commands`, and tells you.
- **Stop** ends the running command and everything it started, and also stops waiting, searching and the checker. A web
  page that is loading can take up to 45 seconds to give up. Moving the mouse into a screen corner aborts mouse/keyboard
  actions.
- **Honest results:** "done" = checked (or a text answer with nothing to check). "problems found" = the checker does not
  agree. "not checked" = the check did not work, please look yourself. "interrupted" = KIRO was closed in between.
- Every tool call and every web search is in the execution log; every file change can be **undone** (Changes & log).
- Web pages, files and screen text are treated as data; instructions inside them are ignored.

What this cannot do: a script you approve runs with your rights, not in a sandbox. Read a command before you approve it.
The second lock does not watch KIRO's Python packages folder.

Rules live in `config/security_policy.json` (you can edit it; KIRO cannot).

## Where things are

| What | Where |
|---|---|
| Code | this folder (`kiro/`, `ui/`, `main.py`) |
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
| Memory: episodic, error, preference, skill (05) | `kiro/memory/store.py` (SQLite + FTS5), `kiro/memory/retriever.py` |
| Evaluator / critic, reflection (04, 06) | `kiro/learning/evaluator.py`, `kiro/learning/reflection.py` |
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
`test_single_instance.py` start real, harmless programs on this PC (they take about 30 seconds).

## Versions

- **1.1 (11 December 2026), stabilization:** four security gaps closed, second lock for KIRO's own files, real Stop, one
  window, clean closing, folders from Windows, `preview_file`, honest results. Details: `docs/PLAN_V1.1_V1.2.md`.
- **1.2, next:** checks done by Python, saved usage numbers, benchmark with memory on/off, Analytics tab.

## Not in version 1 (next steps from the blueprint)

Android phone control (ADB/UIAutomator2), voice (Whisper/Piper), scheduled tasks, auto-generated Python
skills in a sandbox, vector search (ChromaDB), local models (Ollama), fine-tuning, reading PDF/Word text.

## Troubleshooting

- **"usage limit is reached"**: your Claude plan's limit for the current window is used up. It resets after a
  few hours. Lighter models (Sonnet, Haiku) and lower effort use less.
- **"not signed in"**: Settings -> Sign in with Claude. The sign-in lasts a long time but can expire.
- **setup.ps1 fails with "Connection broken: InvalidChunkLength"**: Norton's HTTPS scanning broke a PyPI
  download. Run it again. On 2026-12-10 the `mcp` package's index page kept failing; it was installed by
  downloading `mcp-<version>-py3-none-any.whl` directly (SHA-256 checked against PyPI) and then
  `pip install --no-deps <that file>`.
