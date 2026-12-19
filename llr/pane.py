"""Run a command in a pseudo-terminal and keep its output as plain text lines."""
import errno
import fcntl
import os
import pty
import re
import select
import signal
import struct
import termios
import time

CSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
ESC2 = re.compile(r"\x1b[()#%][0-9A-Za-z]|\x1b[=>78DEHMNOZc]")


def strip_ansi(s):
    return ESC2.sub("", OSC.sub("", CSI.sub("", s)))


class TermBuffer:
    """Very small terminal model: lines, carriage return, backspace."""

    def __init__(self, maxlines=3000):
        self.lines = [""]
        self.col = 0
        self.maxlines = maxlines
        self.pending = b""
        self.esc_tail = ""

    def feed(self, data):
        raw = self.pending + data
        try:
            s = raw.decode("utf-8")
            self.pending = b""
        except UnicodeDecodeError as e:
            if e.start >= len(raw) - 3:  # incomplete multi-byte tail
                s = raw[:e.start].decode("utf-8", "replace")
                self.pending = raw[e.start:]
            else:
                s = raw.decode("utf-8", "replace")
                self.pending = b""
        s = self.esc_tail + s
        self.esc_tail = ""
        s = strip_ansi(s)
        i = s.find("\x1b")
        if i != -1:  # incomplete escape sequence, keep for the next chunk
            tail = s[i:]
            s = s[:i]
            if len(tail) < 40:
                self.esc_tail = tail
        for ch in s:
            if ch == "\n":
                self.lines.append("")
                self.col = 0
            elif ch == "\r":
                self.col = 0
            elif ch in "\b\x7f":
                self.col = max(0, self.col - 1)
            elif ch == "\t":
                self._put(" " * (8 - self.col % 8))
            elif ch >= " ":
                self._put(ch)
        if len(self.lines) > self.maxlines:
            del self.lines[: len(self.lines) - self.maxlines]

    def _put(self, text):
        for ch in text:
            line = self.lines[-1]
            if self.col < len(line):
                line = line[: self.col] + ch + line[self.col + 1:]
            else:
                line = line.ljust(self.col) + ch
            self.lines[-1] = line
            self.col += 1


class PtyRun:
    def __init__(self, argv, rows=24, cols=80, env=None):
        self.argv = argv
        self.rc = None
        self.eof = False
        pid, fd = pty.fork()
        if pid == 0:  # child
            try:
                if env:
                    os.environ.update(env)
                os.execvp(argv[0], argv)
            except Exception as e:  # pragma: no cover
                os.write(2, ("cannot start: %s\n" % e).encode())
            os._exit(127)
        self.pid, self.fd = pid, fd
        self.set_size(rows, cols)

    def set_size(self, rows, cols):
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def set_echo(self, on):
        try:
            attrs = termios.tcgetattr(self.fd)
            if on:
                attrs[3] |= termios.ECHO
            else:
                attrs[3] &= ~termios.ECHO
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        except (termios.error, OSError):
            pass

    def read(self, timeout=0.0):
        """Return bytes, or None when nothing is available."""
        if self.eof:
            return None
        try:
            r, _, _ = select.select([self.fd], [], [], timeout)
        except (OSError, ValueError):
            self.eof = True
            return None
        if not r:
            return None
        try:
            data = os.read(self.fd, 65536)
        except OSError as e:
            if e.errno == errno.EIO:
                self.eof = True
                return None
            raise
        if not data:
            self.eof = True
            return None
        return data

    def write(self, data):
        try:
            os.write(self.fd, data)
        except OSError:
            pass

    def poll(self):
        if self.rc is None:
            try:
                pid, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                self.rc = -1
                return self.rc
            if pid:
                self.rc = os.waitstatus_to_exitcode(status)
        return self.rc

    def signal(self, sig):
        try:
            os.killpg(self.pid, sig)
        except OSError:
            pass

    def terminate(self):
        self.signal(signal.SIGINT)
        time.sleep(0.2)
        if self.poll() is None:
            self.signal(signal.SIGTERM)

    def close(self):
        if self.poll() is None:
            self.signal(signal.SIGTERM)
            time.sleep(0.1)
            if self.poll() is None:
                self.signal(signal.SIGKILL)
                try:
                    os.waitpid(self.pid, 0)
                except ChildProcessError:
                    pass
        try:
            os.close(self.fd)
        except OSError:
            pass
