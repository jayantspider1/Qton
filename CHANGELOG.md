# Changelog

Every version of KIRO Pro is a git tag (`vX.Y.Z`). Dates are the day the version was finished.

## 2.1.1 (15 December 2026): drop-down lists

- Notices which open program a request means, also when the words only stand in the program's lists.
- Lists that a program draws itself are read in the window picture, opened, scrolled and checked. When KIRO reads a different
  entry than the one asked for, it says so and chooses nothing.
- Open lists of older Windows programs no longer make the window look frozen.
- Only the list that belongs to a drop-down counts. Before, an open list of another window could be read and clicked.
- More private words (door codes, plurals such as "PINs"). Every "Book ..." button asks first.
- A drop-down inside a table cell can be changed. Small writing is read once more at a larger size.
- Measured on 24 new sealed tasks (Claude Haiku 5.5, one try each): 19 of 24, version 2.1.0: 16 of 24.
- 1,178 automated tests.

## 2.1.0 (14 December 2026): seeing and using Windows programs

- Menus, drop-downs, trees, tables, dates, sliders and boxes by direct commands.
- Four results: done, failed, not sure, cancelled. An uncertain final step is never repeated by itself.
- Safe element numbers. The element is checked again right before every action.
- One permission rule for every way to press something: a command, a click, a key, recognised text.
- A window picture shows that window only. Password fields and private numbers are covered on the PC before anything is sent.
- Measured on 24 sealed tasks: 16 of 24, version 2.0.1: 9 of 24.
- 975 automated tests.

## 2.0.1 (12 December 2026)

- Lessons name the exact fact instead of a general hint, and the short form keeps exact values.

## 2.0.0 (12 December 2026): memory that understands

- Lessons are found by meaning and by words, with a small language model that runs on the PC.
- Suggestions for repeated and contradicting lessons, versions of lessons, "approved" kept apart from "tested", a size limit.
- A benchmark with 100 tasks and a filter for private data.

## 1.2.1 (11 December 2026)

- Safety rules for buttons and fields in other languages and in disguise, network names of the PC, protected programs by path.

## 1.2.0 (11 December 2026): measurable intelligence

- Results are checked by Python, not only by the model. Usage numbers are saved, corrections can be typed in the chat.
- A benchmark with memory on and off, known mistakes replayed, an Analytics tab.

## 1.1.0 (11 December 2026): stabilisation

- Four security gaps closed, a second lock for KIRO's own files, a real Stop, one window, clean closing, folders from Windows,
  file previews, honest results.

## 1.0.0 (11 December 2026): first version

- Desktop chat window. KIRO plans and does tasks with files, folders, programs, commands and websites, checks its own work and
  asks before anything risky. The permission rules are enforced in code, outside the model.
- Lessons from your corrections, saved only after you approve them.
