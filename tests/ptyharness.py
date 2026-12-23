"""PTY based harness for real end-to-end tmux integration tests.

These helpers need a PTY device (Linux devpts).  If your environment lacks
/dev/ptmx, run the integration suite through tests/run_integration.sh, which
re-executes inside a private mount namespace with devpts mounted.
"""

from __future__ import annotations

import codecs
import fcntl
import os
import pty
import re
import select
import shlex
import signal
import struct
import subprocess
import tempfile
import termios
import time

try:
    import pyte

    _orig_rds = pyte.Screen.report_device_status
    pyte.Screen.report_device_status = lambda self, mode=0, **kw: _orig_rds(self, mode)
except Exception:  # pragma: no cover
    pyte = None

DEFAULT_PREFIX = b"\x02"
TMUX_BIN = os.environ.get("TMUX_BIN") or "tmux"


def sh_quote(cmd: str) -> str:
    return "bash -c " + shlex.quote(cmd)


def fill_cmd(marker: str, lines: int = 80) -> str:
    return sh_quote(f'for i in $(seq 1 {lines}); do echo "{marker}-$i"; done; sleep 900')


class TmuxTestServer:
    def __init__(self, name: str) -> None:
        self.socket = f"ovit_{os.getpid()}_{name}"
        self.tmpdir = tempfile.mkdtemp(prefix="ovit_")
        self.tmux("start-server")

    def tmux(self, *args, timeout: float = 8.0) -> subprocess.CompletedProcess:
        argv = [TMUX_BIN, "-L", self.socket] + [str(a) for a in args]
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)

    def out(self, *args, timeout: float = 8.0) -> str:
        proc = self.tmux(*args, timeout=timeout)
        if proc.returncode != 0:
            raise AssertionError(f"tmux {args} failed: {proc.stderr.strip()}")
        return proc.stdout

    def bind_overview(self, key: str = "g", alt: str | None = "M-g") -> None:
        """Bind the native ``overview`` command for integration tests.

        The patch intentionally ships with no default key binding; users add
        their own ``bind-key ... overview`` lines in tmux.conf.
        """
        proc = self.tmux("bind-key", key, "overview")
        if proc.returncode != 0:
            raise AssertionError(f"bind-key {key} overview failed: {proc.stderr}")
        if alt is not None:
            proc = self.tmux("bind-key", "-n", alt, "overview")
            if proc.returncode != 0:
                raise AssertionError(f"bind-key -n {alt} overview failed: {proc.stderr}")

    def list_clients(self):
        out = self.out(
            "list-clients",
            "-F",
            "#{client_name}\x1f#{session_name}\x1f#{window_index}\x1f#{pane_id}\x1f#{client_width}\x1f#{client_height}",
        )
        clients = []
        for line in out.splitlines():
            if line.strip():
                name, session, widx, pid, w, h = line.split("\x1f")
                clients.append(
                    {
                        "name": name,
                        "session": session,
                        "window": widx,
                        "pane": pid,
                        "width": int(w),
                        "height": int(h),
                    }
                )
        return clients

    def client_for_session(self, session: str) -> str:
        for c in self.list_clients():
            if c["session"] == session:
                return c["name"]
        raise AssertionError(f"no client attached to session {session}: {self.list_clients()}")

    def pane_sizes(self):
        out = self.out("list-panes", "-a", "-F", "#{pane_id} #{pane_width}x#{pane_height}")
        sizes = {}
        for line in out.splitlines():
            if line.strip():
                pid, size = line.split()
                sizes[pid] = size
        return sizes

    def kill(self) -> None:
        try:
            self.tmux("kill-server", timeout=3.0)
        except Exception:
            pass

    def cleanup(self) -> None:
        self.kill()
        try:
            import shutil

            shutil.rmtree(self.tmpdir, ignore_errors=True)
        except Exception:
            pass
        socket_dir = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}")
        try:
            os.unlink(os.path.join(socket_dir, self.socket))
        except OSError:
            pass


class TmuxTerminal:
    """Attached tmux client in a PTY, with its screen emulated by pyte."""

    def __init__(self, server: TmuxTestServer, target: str, cols: int = 120, rows: int = 36) -> None:
        self.server = server
        self.cols = cols
        self.rows = rows
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        pid, fd = pty.fork()
        if pid == 0:  # child
            try:
                os.environ["TERM"] = "tmux-256color"
                os.environ.pop("TMUX", None)
                os.environ.pop("TMUX_PANE", None)
                os.execvp(TMUX_BIN, [TMUX_BIN, "-L", server.socket, "attach", "-t", target])
            finally:
                os._exit(1)
        self.pid = pid
        self.fd = fd
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.Stream(self.screen)
        self._closed = False

    def pump(self, duration: float = 0.25) -> None:
        if self._closed:
            return
        end = time.monotonic() + duration
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            try:
                ready, _, _ = select.select([self.fd], [], [], min(0.05, remaining))
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                break
            if not data:
                break
            text = self.decoder.decode(data)
            if text:
                self.stream.feed(text)

    def send(self, data) -> None:
        if isinstance(data, str):
            data = data.encode("utf-8")
        os.write(self.fd, data)

    def send_keys(self, *chunks, delay: float = 0.22) -> None:
        for chunk in chunks:
            self.send(chunk)
            time.sleep(delay)
            self.pump(0.08)

    def text(self) -> str:
        return "\n".join(line.rstrip() for line in self.screen.display)

    def wait_until(self, predicate, timeout: float = 4.0, what: str = "condition") -> None:
        deadline = time.monotonic() + timeout
        last = ""
        while time.monotonic() < deadline:
            self.pump(0.12)
            last = self.text()
            if predicate(last):
                return
        raise AssertionError(f"timeout waiting for {what}; screen:\n{last}")

    def wait_text(self, needle: str, timeout: float = 4.0) -> None:
        self.wait_until(lambda t: needle in t, timeout, f"text {needle!r}")

    def wait_no_text(self, needle: str, timeout: float = 4.0) -> None:
        self.wait_until(lambda t: needle not in t, timeout, f"removal of {needle!r}")

    def resize(self, cols: int, rows: int) -> None:
        self.cols, self.rows = cols, rows
        self.screen.resize(rows, cols)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        try:
            os.kill(self.pid, signal.SIGWINCH)
        except ProcessLookupError:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            os.kill(self.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            os.close(self.fd)
        except OSError:
            pass
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            pass

    # ---- high level actions ------------------------------------------------
    def open_overview(self, prefix: bytes = DEFAULT_PREFIX, key: bytes = b"g", timeout: float = 5.0) -> None:
        self.send_keys(prefix, key)
        self.wait_text("监控总览", timeout)

    def close_overview_with_chord(self, prefix: bytes = DEFAULT_PREFIX, key: bytes = b"g", timeout: float = 5.0) -> None:
        self.send_keys(prefix, key)
        self.wait_no_text("监控总览", timeout)


def selected_rank(text: str):
    m = re.search(r"▌\s*(\d+)\s", highlight_line(text))
    return int(m.group(1)) if m else None


def highlight_line(text: str) -> str:
    for line in text.splitlines():
        if "▌" in line:
            return line
    return ""


def card_labels(text: str):
    return re.findall(r"(\w+):(\d+)\.(\d+)", text)


def require_integration():
    def decorator(cls):
        if pyte is None:
            cls.__unittest_skip__ = True
            cls.__unittest_skip_why__ = "pyte is required for integration tests (pip install pyte)"
        return cls

    return decorator
