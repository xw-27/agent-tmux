import os
import re
import shlex
import subprocess
import time
import unittest

from ptyharness import (
    DEFAULT_PREFIX,
    TMUX_BIN,
    TmuxTerminal,
    TmuxTestServer,
    card_labels,
    fill_cmd,
    highlight_line,
    pyte,
    selected_rank,
    sh_quote,
)

PREFIX = DEFAULT_PREFIX


def read_text(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def is_skipped():
    if pyte is None:
        return "pyte not installed"
    return None


class IntegrationBase(unittest.TestCase):
    def setUp(self):
        if pyte is None:
            self.skipTest("pyte is required for integration tests (pip install pyte)")
        if not os.path.exists("/dev/ptmx"):
            self.skipTest("PTY device unavailable; run tests/run_integration.sh")
        self.server = TmuxTestServer(self._testMethodName[:20])
        self.terminals = []

    def tearDown(self):
        for t in self.terminals:
            t.close()
        self.server.cleanup()

    def terminal(self, target, cols=120, rows=36):
        t = TmuxTerminal(self.server, target, cols, rows)
        self.terminals.append(t)
        return t

    def pane_map(self):
        out = self.server.out(
            "list-panes",
            "-a",
            "-F",
            "#{pane_id}\x1f#{session_name}\x1f#{window_index}\x1f#{pane_index}\x1f#{pane_active}\x1f#{window_zoomed_flag}",
        )
        rows = []
        for line in out.splitlines():
            if not line.strip():
                continue
            pid, sess, widx, pidx, active, zoom = line.split("\x1f")
            rows.append(
                {
                    "id": pid,
                    "session": sess,
                    "window": int(widx),
                    "pane": int(pidx),
                    "active": active == "1",
                    "zoom": zoom == "1",
                }
            )
        return rows

    def pid_of(self, session, window, pane):
        for row in self.pane_map():
            if row["session"] == session and row["window"] == window and row["pane"] == pane:
                return row["id"]
        raise AssertionError(f"pane not found: {session}:{window}.{pane} -> {self.pane_map()}")

    def client_state(self, client):
        for c in self.server.list_clients():
            if c["name"] == client:
                return f"{c['session']}\x1f{c['window']}\x1f{c['pane']}"
        raise AssertionError(f"client {client} not attached: {self.server.list_clients()}")

    def wait_highlight(self, term, label, timeout=3.0):
        term.wait_until(lambda t: label in highlight_line(t), timeout, f"highlight on {label}")


class OpenCloseTests(IntegrationBase):
    def test_open_close_and_zero_intrusion(self):
        s = self.server
        log = os.path.join(s.tmpdir, "winch.log")
        cmd = sh_quote(
            f"trap 'echo W $(stty size | tr \" \" x) >> {log}' WINCH; "
            "for i in $(seq 1 80); do echo winch-$i; done; while :; do sleep 0.1; done"
        )
        s.tmux("new-session", "-d", "-s", "main", "-x", "120", "-y", "36", cmd)
        s.tmux("split-window", "-d", "-t", "main:0", fill_cmd("codex"))
        s.tmux("new-session", "-d", "-s", "ops", "-x", "120", "-y", "36", fill_cmd("pytest"))
        s.bind_overview()

        term = self.terminal("main", 120, 36)
        term.wait_text("winch-80")
        term.pump(0.6)
        baseline_winch = read_text(log)
        sizes_before = s.pane_sizes()

        term.open_overview()
        text = term.text()
        self.assertIn("main:0.0", text)
        self.assertIn("ops:0.0", text)
        self.assertIn("main:0.0", highlight_line(text))  # origin pane selected
        self.assertEqual(s.pane_sizes(), sizes_before)
        self.assertEqual(read_text(log), baseline_winch)

        # Prefix + g closes from inside the overlay.
        term.close_overview_with_chord()
        term.pump(0.3)
        self.assertNotIn("监控总览", term.text())
        self.assertEqual(s.pane_sizes(), sizes_before)
        self.assertEqual(read_text(log), baseline_winch)
        self.assertIn("winch-80", term.text())

        # Alt + g opens from anywhere and closes again while the overlay has focus.
        term.send_keys(b"\x1bg")
        term.wait_text("监控总览")
        self.assertEqual(s.pane_sizes(), sizes_before)
        term.send_keys(b"\x1bg")
        term.wait_no_text("监控总览")
        self.assertEqual(s.pane_sizes(), sizes_before)

        # Esc closes and restores the original view.
        term.open_overview()
        term.send_keys(b"\x1b")
        term.wait_no_text("监控总览")
        term.pump(0.3)
        self.assertIn("winch-80", term.text())
        self.assertEqual(s.pane_sizes(), sizes_before)
        self.assertEqual(read_text(log), baseline_winch)

        # q also closes.
        term.open_overview()
        term.send_keys(b"q")
        term.wait_no_text("监控总览")
        self.assertEqual(s.pane_sizes(), sizes_before)
        self.assertEqual(read_text(log), baseline_winch)


class ManualLaunchTests(IntegrationBase):
    def test_cli_launch_returns_immediately(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "main", "-x", "100", "-y", "30", fill_cmd("m0"))
        s.tmux("split-window", "-d", "-t", "main:0", fill_cmd("m1"))
        term = self.terminal("main:0", 100, 30)
        term.wait_text("m0-80")
        term.pump(0.4)
        sizes = s.pane_sizes()

        started = time.monotonic()
        proc = s.tmux("overview", timeout=3.0)
        elapsed = time.monotonic() - started
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLess(elapsed, 2.0, "overview command must not block the CLI")

        term.wait_text("监控总览", 4)
        self.assertIn("main:0.0", highlight_line(term.text()))
        self.assertEqual(s.pane_sizes(), sizes)

        term.send_keys(b"\x1b")
        term.wait_no_text("监控总览")
        term.pump(0.3)
        self.assertIn("m0-80", term.text())
        self.assertEqual(s.pane_sizes(), sizes)


class PeekTests(IntegrationBase):
    def test_live_activity_peek_and_no_resize(self):
        s = self.server
        ticking = sh_quote("i=0; while :; do i=$((i+1)); echo tick-$i; sleep 0.18; done")
        s.tmux("new-session", "-d", "-s", "main", "-x", "120", "-y", "36", ticking)
        s.tmux("new-session", "-d", "-s", "ops", "-x", "120", "-y", "36", fill_cmd("static"))
        s.bind_overview()
        term = self.terminal("main", 120, 36)
        term.wait_text("tick-")
        s.tmux("run-shell", "true")
        term.pump(0.4)
        sizes_before = s.pane_sizes()

        term.open_overview()
        # Output keeps changing -> active border / live dot appears automatically.
        term.wait_until(lambda t: "●" in t and "监控总览" in t, 4.0, "live activity dot")
        self.assertEqual(s.pane_sizes(), sizes_before)

        term.send_keys(b" ")
        term.wait_text("窥视 1/")
        self.assertEqual(s.pane_sizes(), sizes_before)
        text1 = term.text()
        self.assertIn("窥视 1/", text1)
        ticks1 = [int(x) for x in re.findall(r"tick-(\d+)", text1)]
        self.assertTrue(ticks1)
        term.pump(0.8)
        ticks2 = [int(x) for x in re.findall(r"tick-(\d+)", term.text())]
        self.assertTrue(ticks2)
        self.assertGreater(max(ticks2), max(ticks1))  # live stream continues in peek
        self.assertEqual(s.pane_sizes(), sizes_before)

        # Space returns to grid without changing pane geometry.
        term.send_keys(b" ")
        term.wait_until(lambda t: "监控总览" in t and "▌ 窥视" not in t, 3.0, "back to grid")
        self.assertEqual(selected_rank(term.text()), 1)
        self.assertEqual(s.pane_sizes(), sizes_before)

        # Enter from peek jumps into the peeked terminal.
        term.send_keys(b" ")
        term.wait_text("窥视 1/")
        term.send_keys(b"\r")
        term.wait_no_text("监控总览")
        self.assertEqual(s.pane_sizes(), sizes_before)


class JumpMemoryZoomTests(IntegrationBase):
    def test_enter_jump_focus_memory_and_zoom_hidden_pane(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "main", "-x", "120", "-y", "36", fill_cmd("main0"))
        s.tmux("split-window", "-d", "-t", "main:0", fill_cmd("main1"))
        s.tmux("new-session", "-d", "-s", "ops", "-x", "120", "-y", "36", fill_cmd("ops0"))
        s.tmux("new-window", "-d", "-t", "ops", "-n", "zoomwin", fill_cmd("zoomactive"))
        s.tmux("split-window", "-d", "-t", "ops:1", fill_cmd("zoomhidden"))
        s.tmux("resize-pane", "-Z", "-t", "ops:1.0")
        s.bind_overview()

        pane_main1 = self.pid_of("main", 0, 1)
        pane_zoom_active = self.pid_of("ops", 1, 0)
        pane_zoom_hidden = self.pid_of("ops", 1, 1)

        term = self.terminal("main", 120, 36)
        term.wait_text("main0-80")
        term.pump(0.4)
        sizes_before = s.pane_sizes()
        client_main = s.client_for_session("main")

        term.open_overview()
        self.wait_highlight(term, "main:0.0")
        # Move to the second split pane, then Enter jumps into it.
        term.send_keys(b"\x1b[C")
        self.wait_highlight(term, "main:0.1")
        term.send_keys(b"\r")
        term.wait_no_text("监控总览")
        term.pump(0.4)
        state = self.client_state(client_main)
        self.assertTrue(state.endswith(pane_main1), state)
        self.assertTrue(state.startswith("main"), state)
        self.assertIn("main1-80", term.text())
        self.assertEqual(s.pane_sizes(), sizes_before)

        # Re-open: focus memory lands on the pane we just came from.
        term.open_overview()
        self.wait_highlight(term, "main:0.1")
        self.assertEqual(selected_rank(term.text()), 2)

        # Every real pane is listed, including the hidden one under zoom.
        text = term.text()
        self.assertIn("ops:1.0", text)
        self.assertIn("ops:1.1", text)
        self.assertIn("[Z]", text)

        # Jump straight into the hidden (non-active) pane of the zoomed window.
        term.send_keys(b"\x1b[F")  # END -> last card
        self.wait_highlight(term, "ops:1.1")
        term.send_keys(b"\r")
        term.wait_no_text("监控总览")
        term.pump(0.5)
        cn = s.client_for_session("ops")
        state = self.client_state(cn)
        self.assertTrue(state.startswith("ops\x1f1\x1f"), state)
        self.assertEqual(state.split("\x1f")[2], pane_zoom_hidden)
        # Native behaviour: selecting the hidden pane unzoomed the window.
        zoom_rows = [r for r in self.pane_map() if r["session"] == "ops" and r["window"] == 1]
        self.assertEqual(len(zoom_rows), 2)
        self.assertFalse(any(r["zoom"] for r in zoom_rows))
        active = [r["id"] for r in zoom_rows if r["active"]]
        self.assertEqual(active, [pane_zoom_hidden])
        self.assertNotEqual(pane_zoom_active, pane_zoom_hidden)
        self.assertIn("zoomhidden-80", term.text())

        # Re-open remembers the target even after the zoom state changed.
        term.open_overview()
        self.wait_highlight(term, "ops:1.1")
        term.send_keys(b"\x1b")
        term.wait_no_text("监控总览")
        self.assertEqual(self.client_state(cn).split("\x1f")[2], pane_zoom_hidden)


class DestructionTests(IntegrationBase):
    def test_destroyed_targets_reflow_and_toast(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "main", "-x", "120", "-y", "36", fill_cmd("main0"))
        s.tmux("new-session", "-d", "-s", "ops", "-x", "120", "-y", "36", fill_cmd("ops-a"))
        for name in ("ops-b", "ops-c", "ops-d"):
            s.tmux("split-window", "-d", "-t", "ops:0", fill_cmd(name))
        s.bind_overview()
        term = self.terminal("main", 120, 36)
        term.wait_text("main0-80")
        term.pump(0.4)
        term.open_overview()
        term.wait_text("5 终端")
        self.wait_highlight(term, "main:0.0")

        # Select the first ops pane and let the "agent" destroy it.
        term.send_keys(b"\x1b[C")
        self.wait_highlight(term, "ops:0.0")
        victim = self.pid_of("ops", 0, 0)
        s.tmux("kill-pane", "-t", victim)
        term.wait_text("目标终端已关闭")
        term.wait_text("4 终端")
        term.wait_text("焦点已顺移至相邻终端")
        text = term.text()
        self.assertTrue(highlight_line(text), text)
        self.assertIn("ops:0.0", highlight_line(text))  # neighbour took the slot

        # Peek the last remaining ops pane, then destroy it while peeking.
        term.send_keys(b"\x1b[F")  # END
        self.wait_highlight(term, "ops:0.2")
        peek_victim = self.pid_of("ops", 0, 2)
        term.send_keys(b" ")
        term.wait_text("窥视 4/")
        s.tmux("kill-pane", "-t", peek_victim)
        term.wait_text("窥视中的终端已关闭")
        term.wait_until(lambda t: "▌ 窥视" not in t and "监控总览" in t, 3.0, "peek closed on death")
        term.wait_text("已返回总览")
        term.wait_text("3 终端")
        text = term.text()
        self.assertTrue(highlight_line(text), text)
        self.assertEqual(len(card_labels(text)), 3)


class PaginationTests(IntegrationBase):
    def test_pages_number_jump_and_page_memory(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "team", "-x", "80", "-y", "24", fill_cmd("pane0"))
        for i in range(1, 11):
            s.tmux("new-window", "-d", "-t", "team", "-n", f"agent-{i}", fill_cmd(f"pane{i}"))
        s.bind_overview()
        term = self.terminal("team:0", 80, 24)
        term.wait_text("pane0-80")
        term.pump(0.4)
        term.open_overview()
        term.wait_text("1/3 页")
        self.assertEqual(selected_rank(term.text()), 1)

        term.send_keys(b"\x1b[6~")  # PgDn
        term.wait_text("2/3 页")
        term.wait_until(lambda t: "team:4.0" in highlight_line(t), 3.0, "page 2 first card selected")
        self.assertEqual(selected_rank(term.text()), 1)

        # Number key on this page jumps directly into the 2nd card (window 5).
        term.send_keys(b"2")
        term.wait_no_text("监控总览")
        term.pump(0.4)
        client = s.client_for_session("team")
        state = self.client_state(client)
        self.assertEqual(state.split("\x1f")[1], "5", state)
        self.assertIn("pane5-80", term.text())

        # Re-open: remembered focus brings back page 2 and the same card.
        term.open_overview()
        term.wait_text("2/3 页")
        self.wait_highlight(term, "team:5.0")
        self.assertEqual(selected_rank(term.text()), 2)
        term.send_keys(b"\x1b")
        term.wait_no_text("监控总览")


class MouseTests(IntegrationBase):
    def test_click_selects_and_double_click_enters(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "main", "-x", "120", "-y", "36", fill_cmd("pane-a"))
        s.tmux("split-window", "-d", "-t", "main:0", fill_cmd("pane-b"))
        s.tmux("new-window", "-d", "-t", "main", "-n", "w1", fill_cmd("pane-c"))
        s.tmux("split-window", "-d", "-t", "main:1", fill_cmd("pane-d"))
        s.bind_overview()
        term = self.terminal("main:0", 120, 36)
        term.wait_text("pane-a-80")
        term.pump(0.4)
        term.open_overview()
        self.wait_highlight(term, "main:0.0")

        # Single click on the bottom-left card selects it (3x2 grid at 120x36).
        term.send(b"\x1b[<0;10;22M")
        time.sleep(0.04)
        term.send(b"\x1b[<0;10;22m")
        self.wait_highlight(term, "main:1.1", 2.0)
        self.assertEqual(selected_rank(term.text()), 4)

        # A quick second double-click on the same card jumps into that pane.
        term.send(b"\x1b[<0;10;22M")
        time.sleep(0.04)
        term.send(b"\x1b[<0;10;22m")
        term.wait_no_text("监控总览", 3.0)
        term.pump(0.4)
        client = s.client_for_session("main")
        self.assertEqual(self.client_state(client).split("\x1f")[1:], ["1", "%3"])
        self.assertIn("pane-d-80", term.text())


class MultiClientTests(IntegrationBase):
    def test_two_clients_are_independent(self):
        s = self.server
        typed = os.path.join(s.tmpdir, "typed.txt")
        reader = sh_quote(f'while IFS= read -r line; do echo GOT:$line >> {typed}; done')
        s.tmux("new-session", "-d", "-s", "alpha", "-x", "80", "-y", "24", reader)
        s.tmux("new-session", "-d", "-s", "beta", "-x", "100", "-y", "28", fill_cmd("beta0"))
        s.tmux("split-window", "-d", "-t", "beta:0", fill_cmd("beta1"))
        s.bind_overview()

        term_a = self.terminal("beta", 100, 28)
        term_b = self.terminal("alpha", 80, 24)
        term_a.wait_text("beta0-80")
        term_b.pump(0.5)
        term_a.pump(0.3)
        sizes_before = s.pane_sizes()
        cn_a = s.client_for_session("beta")
        cn_b = s.client_for_session("alpha")

        term_a.open_overview()
        term_a.wait_text("监控总览")
        self.assertNotIn("监控总览", term_b.text())

        # Client B keeps typing into its shell while Client A watches the wall.
        term_b.send("hello-from-b\r")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and "GOT:hello-from-b" not in read_text(typed):
            time.sleep(0.1)
            term_b.pump(0.05)
        self.assertIn("GOT:hello-from-b", read_text(typed))
        self.assertIn("监控总览", term_a.text())
        self.assertTrue(
            self.client_state(cn_a).startswith("beta\x1f"),
            f"state={self.client_state(cn_a)!r} clients={s.list_clients()} cn_a={cn_a!r}",
        )

        # Client B opens its own overlay, sized for its own terminal.
        term_b.open_overview()
        term_b.wait_text("监控总览")
        self.assertIn("监控总览", term_a.text())
        self.assertEqual(s.pane_sizes(), sizes_before)

        # Closing B leaves A's overlay untouched.
        term_b.send_keys(b"q")
        term_b.wait_no_text("监控总览")
        self.assertIn("监控总览", term_a.text())

        # Closing A reveals its original view again; geometry never changed.
        term_a.send_keys(b"\x1b")
        term_a.wait_no_text("监控总览")
        term_a.pump(0.3)
        self.assertIn("beta0-80", term_a.text())
        self.assertEqual(s.pane_sizes(), sizes_before)
        self.assertEqual(s.client_for_session("beta"), cn_a)
        self.assertEqual(s.client_for_session("alpha"), cn_b)


class ConfigTests(IntegrationBase):
    def test_custom_key_and_disabled_alt_binding(self):
        s = self.server
        s.tmux("new-session", "-d", "-s", "main", "-x", "100", "-y", "30", fill_cmd("main"))
        s.tmux("set-option", "-g", "@overview-key", "x")
        s.tmux("set-option", "-g", "@overview-alt-key", "off")
        # The patch installs no bindings by default; the user binds overview.
        s.tmux("bind-key", "x", "overview")

        keys_pg = s.out("list-keys", "-T", "prefix", "g")
        self.assertNotIn("overview", keys_pg)
        keys_px = s.out("list-keys", "-T", "prefix", "x")
        self.assertIn("overview", keys_px)
        alt = s.tmux("list-keys", "-T", "root", "M-g").stdout
        self.assertNotIn("overview", alt)

        term = self.terminal("main", 100, 30)
        term.wait_text("main-80")
        term.send_keys(PREFIX, b"x")
        term.wait_text("监控总览")
        # M-g is disabled in the overlay; it must not close it.
        term.send_keys(b"\x1bg")
        term.pump(0.4)
        self.assertIn("监控总览", term.text())
        # Toggle key inside the overlay follows @overview-key too.
        term.send_keys(PREFIX, b"x")
        term.wait_no_text("监控总览")


class WaitPaneTests(IntegrationBase):
    def shell(self, name="w"):
        self.server.tmux(
            "new-session", "-d", "-s", name, "-x", "100", "-y", "20",
            "env PS1='$ ' bash --norc --noprofile",
        )
        r = self.server.tmux("wait-pane", "-t", name, "-m", r"^\$ ?$", "-T", "5000")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_help_needs_no_server(self):
        for flag in ("-h", "--help"):
            r = self.server.tmux("wait-pane", flag)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage: tmux wait-pane", r.stdout)
            self.assertIn("timeout   2", r.stdout)
            self.assertIn("send-keys", r.stdout)
        self.assertNotEqual(self.server.tmux("list-sessions").returncode, 0)

    def test_errors_and_timeout(self):
        self.shell()
        r = self.server.tmux("wait-pane", "-t", "w")
        self.assertEqual(r.returncode, 1)
        self.assertIn("wait-pane -h", r.stderr)
        r = self.server.tmux("wait-pane", "-t", "w", "-m", "(")
        self.assertEqual(r.returncode, 1)
        self.assertIn("bad regex", r.stderr)
        start = time.monotonic()
        r = self.server.tmux("wait-pane", "-t", "w", "-m", "NEVER", "-T", "300")
        self.assertEqual((r.returncode, r.stdout.strip()), (2, "timeout"))
        self.assertLess(time.monotonic() - start, 2.0)

    def test_send_and_match_in_one_sequence(self):
        self.shell()
        start = time.monotonic()
        r = self.server.tmux(
            "send-keys", "-t", "w", "sleep 0.6; echo DONE-$((6*7))", "Enter", ";",
            "wait-pane", "-t", "w", "-m", "^DONE-42$", "-T", "5000",
            "-F", "#{wait_reason}|#{wait_match}", "-l", "2",
        )
        elapsed = time.monotonic() - start
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "match|DONE-42")
        self.assertEqual(lines[1:], ["DONE-42", "$"])
        self.assertGreater(elapsed, 0.5)
        self.assertLess(elapsed, 2.5)

    def test_busy_marker_holds_off_stable(self):
        self.shell()
        start = time.monotonic()
        r = self.server.tmux(
            "send-keys", "-t", "w",
            "clear; echo 'Working... esc to interrupt'; sleep 1.2; clear; echo answer-ready",
            "Enter", ";",
            "wait-pane", "-t", "w", "-c", "-s", "400", "-b", "esc to interrupt",
            "-T", "6000", "-l", "2",
        )
        elapsed = time.monotonic() - start
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["stable", "answer-ready", "$"])
        self.assertGreater(elapsed, 1.4)

    def test_ignored_lines_do_not_count_as_changes(self):
        s = self.server
        s.tmux(
            "new-session", "-d", "-s", "clock", "-x", "80", "-y", "10",
            'while :; do printf "\\rclock %s" "$(date +%s%N)"; sleep 0.05; done',
        )
        r = s.tmux("wait-pane", "-t", "clock", "-s", "400", "-T", "1200")
        self.assertEqual(r.returncode, 2)
        r = s.tmux("wait-pane", "-t", "clock", "-s", "400", "-i", "^clock", "-T", "3000")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stable"))

    def test_exit_status_and_closed_pane(self):
        s = self.server
        self.shell()
        for code in (0, 7, 42):
            r = s.tmux(
                "new-window", "-d", "-n", f"job{code}", f"sleep 0.2; exit {code}", ";",
                "wait-pane", "-t", f"job{code}", "-x", "-T", "5000",
                "-F", "#{wait_reason} #{wait_exit_status}",
            )
            self.assertEqual((r.returncode, r.stdout.strip()), (0, f"exited {code}"))
        s.tmux("new-window", "-d", "-n", "victim", "sleep 30")
        killer = subprocess.Popen(
            ["sh", "-c", f"sleep 0.4; exec {shlex.quote(TMUX_BIN)} -L {s.socket} kill-window -t victim"]
        )
        r = s.tmux("wait-pane", "-t", "victim", "-m", "NEVER", "-T", "5000")
        killer.wait()
        self.assertEqual((r.returncode, r.stdout.strip()), (3, "exited"))

    def test_gone_waits_for_a_line_to_disappear(self):
        s = self.server
        self.shell()
        r = s.tmux(
            "send-keys", "-t", "w", "q=Contin; printf \"${q}ue? \"; read x; clear", "Enter", ";",
            "wait-pane", "-t", "w", "-m", r"^Continue\?$", "-T", "5000",
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "match"))
        r = s.tmux("wait-pane", "-t", "w", "-M", r"Continue\?", "-T", "400")
        self.assertEqual((r.returncode, r.stdout.strip()), (2, "timeout"))
        r = s.tmux(
            "send-keys", "-t", "w", "y", "Enter", ";",
            "wait-pane", "-t", "w", "-M", r"Continue\?", "-T", "5000",
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "gone"))

    def test_prompt_marker_interrupts_any_wait(self):
        s = self.server
        self.shell()
        s.tmux("set", "-p", "-t", "w", "@wait-prompt", r"Allow\? \[y/n\]")
        r = s.tmux(
            "send-keys", "-t", "w", "sleep 0.3; a=Allo; printf \"${a}w? [y/n] \"; read x", "Enter", ";",
            "wait-pane", "-t", "w", "-m", "NEVER", "-T", "5000", "-F", "#{wait_reason}|#{wait_match}",
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (4, "prompt|Allow? [y/n]"))
        # A prompt already on screen only counts once the screen changes.
        r = s.tmux("wait-pane", "-t", "w", "-s", "300", "-T", "3000")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "stable"))
        r = s.tmux("wait-pane", "-t", "w", "-p", "", "-m", "NEVER", "-T", "300")
        self.assertEqual(r.returncode, 2)
        s.tmux("set", "-p", "-t", "w", "@wait-prompt", "(")
        r = s.tmux("wait-pane", "-t", "w", "-s", "100")
        self.assertEqual(r.returncode, 1)
        self.assertIn("@wait-prompt: bad regex", r.stderr)

    def test_busy_marker_from_pane_option(self):
        s = self.server
        self.shell()
        s.tmux("set", "-p", "-t", "w", "@wait-busy", "esc to interrupt")
        start = time.monotonic()
        r = s.tmux(
            "send-keys", "-t", "w",
            "clear; echo 'Working... esc to interrupt'; sleep 1.2; clear; echo answer-ready",
            "Enter", ";",
            "wait-pane", "-t", "w", "-c", "-s", "400", "-T", "6000", "-l", "2",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["stable", "answer-ready", "$"])
        self.assertGreater(time.monotonic() - start, 1.4)

    def test_multiple_targets(self):
        s = self.server
        self.shell("a")
        self.shell("b")
        pane_b = s.out("display", "-p", "-t", "b", "#{pane_id}").strip()
        r = s.tmux(
            "send-keys", "-t", "b", "sleep 0.3; echo B-DONE", "Enter", ";",
            "wait-pane", "-t", "a,b", "-m", "^B-DONE$", "-T", "5000",
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (0, f"match {pane_b}"))
        r = s.tmux("wait-pane", "-t", "a,nosuch", "-s", "100")
        self.assertEqual(r.returncode, 1)

    def test_match_and_tail_reach_scrolled_lines(self):
        s = self.server
        s.tmux(
            "new-session", "-d", "-s", "w", "-x", "60", "-y", "10",
            "env PS1='$ ' bash --norc --noprofile",
        )
        s.tmux("wait-pane", "-t", "w", "-m", r"^\$ ?$", "-T", "5000")
        r = s.tmux(
            "send-keys", "-t", "w", "echo MARK-1; seq 1 50", "Enter", ";",
            "wait-pane", "-t", "w", "-m", "^MARK-1$", "-T", "3000",
        )
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "match"))
        r = s.tmux("wait-pane", "-t", "w", "-s", "200", "-T", "3000", "-l", "25")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "stable")
        self.assertEqual(lines[1:], [str(n) for n in range(27, 51)] + ["$"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
