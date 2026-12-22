---
name: rvdbg-report
description: Use when the person wants a bug written up, or when debugging found something worth reporting - writes reports\YYYY-MM-DD-<slug>.md from the run's evidence for the person to send on.
---

# Writing a bug report

1. **Gather** from this run: `status` (the run's name, the exe variant); the run folder's `run.json` and `actions.jsonl` (the steps, with frames); `log` lines with frames; RON Revived's `Version=` (`<game>\plugins\RON Revived.ini`); the first line of `<game>\plugins\loader.log`; `load-order.txt`; the keys in `ron_camera.ini` that differ from the shipped file; a `crash\crash_<date>_<time>.txt`; the Windows display scale (ask the person). Where these files are: `revived.md`.
2. **Pictures**: keep them only for the report, with `game.screenshot({name: "..."})` in a program.
3. **Write** `reports\YYYY-MM-DD-<slug>.md` (today's date; the slug is two to five words, lower case, joined by hyphens) in the shape of the bug report skeleton in `rules/report.md` (read it now). Result first, then what you verified, then what you did not, with hypotheses marked as such.
4. **Privacy**: put `<user>` for the Windows user name in every path, and leave other players' names out.
5. **Show** it to the person and fix what they point out. Never send it anywhere yourself, and never press the crash panel's Send: the person decides.
6. **Hand it over**: tell the person, in the terminal and with `reply`, "Saved reports\<file>.md: send this file to whoever gave you RoN-RV-Debugger."
