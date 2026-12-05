# Spice Rush bot: read AGENTS.md first

All shared context (competition facts, rules, file ownership per agent, how to run) is in `AGENTS.md`. Read it fully. This file adds only Claude-specific notes.
Current work: `.planning/features/competition-prep/` (handoff.md = plan, status.md = progress).

## Claude-specific rules from Ancusi
- Claude is the reviewer/integrator: review other agents' branches, merge into `spicebot-local`, run tests.
- Don't start building or running until Ancusi says go.
- Answer in the language Ancusi used (often Romanian), short and plain. Ancusi skims.
- Keep check-ins rare (tokens). Long runs go on Ancusi's PC, not the cloud.
- Ponytail mode: smallest complete change. End each reply with what was skipped and any risk.

## Running long jobs
- Run in the VS Code WSL terminal on Ancusi's PC; the PC must not sleep. Claude can read files on the PC (Claude desktop app open) but cannot run WSL commands: give Ancusi one command to paste.
- tune.py: use relative times, e.g. `--league-at +3h --until +5h`. Resume with the same `--run-id`. `--league-at +0m --until +0m` jumps to the final check.
- Git from Claude's device shell needs file-deletion permission (lock files); GitHub is not reachable from there.
