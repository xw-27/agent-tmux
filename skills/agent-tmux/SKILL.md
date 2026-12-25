---
name: agent-tmux
description: Use whenever running, controlling, or waiting on any interactive CLI program, TUI, or other CLI agent in tmux (`tmux new-session`, `send-keys`, `capture-pane`, `wait-pane`). Covers starting sessions, sending input, waiting for one or multiple panes to finish, and handling prompts. Read this before writing any tmux automation or waiting logic.
---

# agent-tmux

Check first: `tmux wait-pane -h` prints the full reference. If the command is unknown, this tmux build is not installed; poll `capture-pane` instead and tell the user.

## Rules

1. Use only sessions you created, with unique names. Never touch other sessions or run `tmux kill-server`.
2. Create sessions with `-x 200 -y 50`; the default 80x24 truncates full-screen programs.
3. Send and wait in one invocation (`send-keys ... \; wait-pane ...`) so no output is missed.
4. Always pass `-T`. A timeout is a result to inspect, not an error.

## Markers

Look at the screen (`tmux capture-pane -p -t job`) while the program works and while it asks something, then store regexes on the pane:

```bash
tmux set -p -t job @wait-busy   'text shown only while working'
tmux set -p -t job @wait-prompt 'text of questions needing an answer'
```

While the busy text is visible, the pane is never `stable`. A visible question ends any wait with status 4.

An accurate busy marker is what keeps a wait from returning early. Raise `-s` only for a program that stays blank for several seconds before its busy text appears; every finished task then also takes that long to report. Alternatively, when a wait returns early, look at the output and wait again.

## Core loop

```bash
tmux new-session -d -s job -x 200 -y 50 'program' \; wait-pane -t job -s 2000 -T 60000 -l 20
# set markers now, then for each message:
tmux send-keys -t job -l 'message' \; wait-pane -t job -s 300 -T 5000
tmux send-keys -t job Enter \; wait-pane -t job -s 3000 -T 900000 -l 60
```

The text and Enter are sent separately because some programs drop an Enter that arrives while they are still drawing pasted text. Programs often echo your message into the transcript, so to check it was submitted, look at the input line, not for the message text. If the text is still in the input line, press Enter again.

| status | reason | action |
|---|---|---|
| 0 | match / gone / stable / exited (with -x) | read the output, continue |
| 2 | timeout | inspect the screen, decide whether to keep waiting |
| 3 | exited | the program ended or the pane closed |
| 4 | prompt | answer the question or ask the user |
| 1 | error | fix the arguments or the target |

## Delegating to other CLI agents

- Hand out small tasks with a clear goal and a done criterion, not one long open-ended task.
- Give parallel workers non-overlapping scopes (files, modules, worktrees).
- Set `@wait-busy` on every worker.
- Wait on all of them in one call and handle whichever returns. Drop it from the list once its work is accepted, then wait on the rest:

```bash
tmux wait-pane -t w0,w1,w2,w3 -s 5000 -T 900000 -l 40   # prints e.g. "stable %5"
```

A worker that is already done returns at once, so finished results never sit unnoticed.

Other uses (regex match, waiting for text to disappear, exit status, scrollback): see `tmux wait-pane -h`. Kill only your own sessions when done.
