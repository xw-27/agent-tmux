---
name: agent-tmux
description: Drive interactive command-line programs (shells, REPLs, TUIs, other CLI agents) inside tmux and wait for them precisely with `tmux wait-pane` instead of guessing sleep times. Use when you need to start a program in tmux, send it input, wait for its output, answer its questions, or run several such programs side by side.
---

# agent-tmux

`wait-pane` is a tmux command added by the agent-tmux build of tmux. It blocks until a pane shows a line, stops changing, asks a question, or exits, then prints one status word and optionally the last lines of output.

## Check the tool first

```bash
tmux -V              # expect "tmux 3.8a-overview"
tmux wait-pane -h    # full reference; works without a running server
```

If `wait-pane` is unknown, this tmux build is not installed. Fall back to `capture-pane` with short polling and tell the user.

## Rules

1. **Use your own sessions.** Give every session a unique name, for example `job-<task>`. Never send keys to, resize or kill sessions you did not create. Never run `tmux kill-server`.
2. **Give the pane a real size.** Detached sessions default to 80x24, which makes full-screen programs wrap and truncate. Create them with `-x 200 -y 50`.
3. **Send and wait in one tmux invocation.** Commands joined with `\;` run back to back inside the server, so output produced right after `send-keys` cannot be missed:

   ```bash
   tmux send-keys -t job 'make test' Enter \; wait-pane -t job -c -s 1500 -l 40 -T 600000
   ```

4. **Use `-c` only right after sending input, in the same invocation.** `-c` ignores everything until the screen changes. On a pane that is already idle, for example a worker that finished before you started waiting, the screen never changes, so the wait hangs until something happens to redraw or `-T` expires. To check whether a running or possibly finished program is done, wait without `-c` and rely on the busy marker:

   ```bash
   tmux wait-pane -t job -s 5000 -T 900000 -l 30   # returns within 5s if job is already idle
   ```

5. **Always pass `-T`.** Pick a timeout that fits the task. A timeout is a result to inspect, not an error.
6. **Act on the exit status**, which matches the printed reason:

   | status | reason | what to do |
   |---|---|---|
   | 0 | `match` / `gone` / `stable` / `exited` with `-x` | read the output and continue |
   | 2 | `timeout` | inspect the screen and decide whether to keep waiting |
   | 3 | `exited` without `-x` | the program ended or the pane closed |
   | 4 | `prompt` | the program is asking something; read it and answer or ask the user |
   | 1 | error | fix the arguments or the target |

## Learn the program's markers once

Before relying on stability, look at the screen while the program is working and when it is waiting for input:

```bash
tmux capture-pane -p -t job
```

Find:

- **busy marker**: text visible only while it works (a spinner line, "running", an elapsed-time counter, "press esc to cancel")
- **prompt marker**: text of questions that need an answer (confirmation dialogs, `[y/n]`, "Allow", "Continue?")
- **noise**: lines that change without meaning anything, such as clocks

Store the markers on the pane so every later wait uses them:

```bash
tmux set -p -t job @wait-busy   'regex for the busy line'
tmux set -p -t job @wait-prompt 'regex for questions'
```

While a line matches `@wait-busy`, the pane is never `stable`. When a line matches `@wait-prompt`, any wait ends with status 4. Override for a single wait with `-b` / `-p`, or turn a marker off with `-p ''`. Pass noise to `-i`.

## Delegating to other CLI agents

When driving another agent's TUI inside tmux:

- **Break work into small, bounded tasks.** Avoid handing off a single long, open-ended task. Split it into focused units with a clear goal, input, and completion criteria so each turn finishes predictably, is easy to verify, and is less likely to stall or drift.
- **Set explicit boundaries and parallelize.** For independent subtasks, give each pane a non-overlapping scope (for example, separate files, modules, or git worktrees) so workers do not conflict. Run them side by side in separate panes.
- **Set the busy marker on every worker** before waiting on it. Without one, a pause between tool calls looks like "done".
- **Wait on all workers in one call, never one at a time.** Waiting on a single pane hides every other worker that finishes or asks a question meanwhile. Wait on the whole set without `-c`, handle the pane that returned, drop it from the list once its work is accepted, and wait again on the rest:

  ```bash
  tmux wait-pane -t w0,w1,w2,w3 -s 5000 -T 900000 -l 40
  # "stable %5": review that worker's result, then
  tmux wait-pane -t w0,w2,w3 -s 5000 -T 900000 -l 40
  ```

  An idle worker that is already done returns immediately, so finished results never sit unnoticed.

## Recipes

Start a program and wait until it is ready for input:

```bash
tmux new-session -d -s job -x 200 -y 50 'program args' \; \
    wait-pane -t job -m 'ready-text-regex' -T 30000 -l 20
```

Submit text to a program with an input box. Send the text literally with `-l`, then Enter as a separate key. Some programs drop a submit that arrives while they are still drawing the pasted text, so wait for the screen to settle before pressing Enter:

```bash
tmux send-keys -t job -l 'your message' \; wait-pane -t job -c -s 300 -T 5000
tmux send-keys -t job Enter \; wait-pane -t job -c -s 2000 -T 900000 -l 60
```

Then check the result. If the text is still sitting in the input line, the submit was lost; press Enter again. Matching the message text is not a reliable check, because the program usually echoes it into its transcript. Instead, identify the input line (for example the line starting with the input prompt character) and wait until no such line still holds text:

```bash
# input line looks like "> your message" while unsent
tmux wait-pane -t job -M '^> [^ ]' -T 3000 || tmux send-keys -t job Enter
```

Navigate a menu one key at a time, letting the screen redraw after each key:

```bash
tmux send-keys -t job Down \; wait-pane -t job -c -s 150 -T 2000 \; \
    send-keys -t job Enter
```

Wait for a dialog or question to go away:

```bash
tmux wait-pane -t job -M 'Continue\?' -T 5000
```

Handle a question (status 4):

```bash
tmux wait-pane -t job -c -s 2000 -T 900000 -F '#{wait_reason}|#{wait_match}' -l 30
# status 4: the printed line is the question; decide, or ask the user, then:
tmux send-keys -t job 'y' \; wait-pane -t job -c -s 1000 -T 900000 -l 30
```

Watch several programs and react to whichever needs attention first:

```bash
tmux wait-pane -t job-a,job-b,job-c -s 3000 -T 900000 -l 30
# prints e.g. "stable %12"; the pane id says which one, and -l shows its output
```

Run a one-shot command and get its exit status:

```bash
tmux new-window -d -n build -t job 'make -j8' \; \
    wait-pane -t job:build -x -F '#{wait_reason} #{wait_exit_status}' -l 30 -T 1800000
```

Read more output than the visible screen. `-l` reaches into the scrollback:

```bash
tmux wait-pane -t job -s 500 -T 5000 -l 200
```

## Cleanup

Kill only what you created, when you are done:

```bash
tmux kill-session -t job
```
