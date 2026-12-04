# Bug reports

Read when you write a bug report. The steps are in skill `rvdbg-report`; save it as `reports\YYYY-MM-DD-<slug>.md`.

## Bug report skeleton
```
# <feature>: <symptom> (RON Revived <version>, or stock)
Result: <what happens>
Expected: <what should happen; quote the feature's comment in ron_camera.ini>
Environment:
- RoN-RV-Debugger <version>; exe <stock or stock+4gb>; Windows display scale <n>%
- RON Revived Version=<...>; loader.log first line; load-order.txt
- ron_camera.ini keys changed from the shipped file: <key=value ...>
Setup: <battle options with the map seed | CtW nation and turn | online lobby>
Steps (frames from actions.jsonl):
1. <frame>: <what was done>
Reproduced: <N> of <M> with restart. RON Revived off: <yes|no|not tried>. Feature off: <yes|no|not tried>.
Evidence: run <name>; log lines with frames; crash_<date>_<time>.txt; kept screenshots
Verified: <what a run showed>
Not verified: <what was not checked>
Hypotheses: <each marked as one>
```

## Before it goes out
- Show it to the person first.
- Take the Windows user name out of paths and other players' names out of the text.
- Never press the crash panel's Send.
