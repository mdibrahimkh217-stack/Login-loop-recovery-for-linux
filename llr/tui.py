"""Text UI for the tty8 recovery console. ASCII only (the Linux console cannot show Bengali)."""
import curses
import os
import re
import platform
import shlex
import shutil
import subprocess
import sys
import textwrap
import time

from . import auth, commandbook, diagnose, disks, files, profiles, reserve, userlog
from . import common as C
from .pane import PtyRun, TermBuffer

ENTER = (10, 13, curses.KEY_ENTER)
BACK = (127, 8, curses.KEY_BACKSPACE)
ESC = 27
RISK_ROLE = {"green": "ok", "yellow": "warn", "red": "bad"}
# Reserve and log actions live in the Command Book (they are tool actions, not shell commands).
TOOL_ENTRIES = [
    {"id": "tool_release", "category": "Reserve & internal tool log", "action": "release", "risk": "yellow",
     "title": "Release the reserve space (frees disk space)", "verified": True,
     "explain": "Deletes the reserve file to free disk space. You can recreate it later."},
    {"id": "tool_recreate", "category": "Reserve & internal tool log", "action": "recreate", "risk": "yellow",
     "title": "Recreate the reserve space (admin password)", "verified": True,
     "explain": "Creates the reserve file again. Needs the admin password."},
    {"id": "tool_log", "category": "Reserve & internal tool log", "action": "log", "risk": "green",
     "title": "Show the internal tool log (last lines)", "verified": True,
     "explain": "Shows the last lines of the tool's own log."},
]
DEBIAN_LOGO = [
    "       _,met$$$$$gg.",
    "    ,g$$$$$$$$$$$$$$$P.",
    "  ,g$$P\"     \"\"\"Y$$.\".",
    " ,$$P'              `$$$.",
    "',$$P       ,ggs.     `$$b:",
    "`d$$'     ,$P\"'   .    $$$",
    " $$P      d$'     ,    $$P",
    " $$:      $$.   -    ,d$$'",
    " $$;      Y$b._   _,d$P'",
    " Y$$.    `.`\"Y$$$$P\"'",
    " `$$b      \"-.__",
    "  `Y$$b",
    "   `Y$$.",
    "     `$$b.",
    "       `Y$$b.",
    "         `\"Y$b._",
    "             `\"\"\"",
]
ARCH_LOGO = [
    "                   -`",
    "                  .o+`",
    "                 `ooo/",
    "                `+oooo:",
    "               `+oooooo:",
    "               -+oooooo+:",
    "             `/:-:++oooo+:",
    "            `/++++/+++++++:",
    "           `/++++++++++++++:",
    "          `/+++ooooooooooooo/`",
    "         ./ooosssso++osssssso+`",
    "        .oossssso-````/ossssss+`",
    "       -osssssso.      :ssssssso.",
    "      :osssssss/        osssso+++.",
    "     /ossssssss/        +ssssooo/-",
    "   `/ossssso+/:-        -:/+osssso+-",
    "  `+sso+:-`                 `.-/+oso:",
    " `++:.                           `-/+/",
    " .`                                 `/",
]


def logo_lines(env):
    distro = env.get("distro", "")
    like = (env.get("like", "") or "").split()
    if distro == "debian" or (distro not in ("arch",) and "debian" in like):
        return DEBIAN_LOGO
    if distro == "arch" or "arch" in like:
        return ARCH_LOGO
    return ["[ no logo for this system ]"]


def _uptime():
    try:
        with open("/proc/uptime", encoding="utf-8") as f:
            s = int(float(f.read().split()[0]))
        return "%dd %02dh %02dm" % (s // 86400, (s % 86400) // 3600, (s % 3600) // 60)
    except (OSError, ValueError, IndexError):
        return "unknown"


def _memory():
    try:
        vals = {}
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                k, _, rest = line.partition(":")
                vals[k] = int(rest.split()[0]) * 1024
        total, avail = vals["MemTotal"], vals.get("MemAvailable", 0)
        return "%s used of %s" % (C.human(total - avail), C.human(total))
    except (OSError, ValueError, KeyError, IndexError):
        return "unknown"


def _root_disk():
    try:
        st = os.statvfs("/")
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        return "%s used of %s (%s free)" % (C.human(total - free), C.human(total), C.human(free))
    except OSError:
        return "unknown"


def _fastfetch_lines():
    exe = shutil.which("fastfetch")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--pipe"], capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [l.rstrip() for l in out.splitlines() if l.strip()]
    return lines or None


def system_info_lines(env, cfg):
    body = _fastfetch_lines()
    if body is None:
        rows = [
            ("Distro", env.get("pretty", "Linux")),
            ("Package manager", env.get("pm", "unknown")),
            ("Display manager", env.get("dm", "unknown")),
            ("Kernel", platform.release()),
            ("Architecture", platform.machine()),
            ("Uptime", _uptime()),
            ("Memory", _memory()),
            ("Root disk", _root_disk()),
            ("Running as", "root" if env.get("root") else "not root"),
        ]
        body = ["%-16s %s" % (k + ":", v) for k, v in rows]
    total = reserve.total_status(cfg)
    body += ["",
             "%-16s %s" % ("Total reserve:", C.human(total) if total else "none"),
             "%-16s %s" % ("Console version:", C.VERSION)]
    return body
SHOT_KEYS = (getattr(curses, "KEY_PRINT", -999), curses.KEY_F12)
# Linux-console palette (normal 0-7, bright 8-15)
PALETTE = ["#000000", "#aa0000", "#00aa00", "#aa5500", "#0000aa", "#aa00aa", "#00aaaa", "#aaaaaa",
           "#555555", "#ff5555", "#55ff55", "#ffff55", "#5555ff", "#ff55ff", "#55ffff", "#ffffff"]
ACS_TEXT = {"q": "\u2500", "x": "\u2502", "l": "\u250c", "k": "\u2510", "m": "\u2514",
            "j": "\u2518", "t": "\u251c", "u": "\u2524", "w": "\u252c", "v": "\u2534",
            "n": "\u253c", "a": "\u2592", "`": "\u25c6", "~": "\u00b7"}
MIN_W, MIN_H = 40, 6  # smallest box (inner size) so even an empty screen looks tidy
PATH_ENV = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/llr/bin"

HELP_LINES = [
    "LOGIN LOOP RECOVERY - HELP", "",
    "Nothing runs by itself. Every command waits for you to press Enter,",
    "and anything that changes the system asks for an admin password.", "",
    "Diagnose      Read-only scan for common login-loop causes, including a safe chkdsk of every drive.",
    "Chkdsk        Pick one drive. Confirms before the scan. Asks again, only if errors were found,",
    "              before any repair. A clean scan does not ask a second time.",
    "Console log & screenshot Logs and screenshots saved in the log folder (GUI Log & Screenshot tab).",
    "              If that drive is not connected, logging is skipped and an error is shown.",
    "Command list  Ready-made commands with explanations and a risk colour:",
    "              green = read-only/safe, yellow = changes something, red = dangerous.",
    "Files         Browse drives, copy, cut, paste and delete files.",
    "              Enter on a .sh file asks permission, then marks it executable and runs it.",
    "              Moving to another drive = copy, verify, then remove the original.",
    "              Moving inside one disk does NOT free space.",
    "Shell         Advanced mode only: raw keyboard input. Profile snippets (F2) are",
    "              typed for you but only run when you press Enter.", "",
    "Keys in the file manager:",
    "  Up/Down move   Enter open   Backspace parent folder   Space mark",
    "  Ctrl+C or c = copy   Ctrl+X or x = cut   Ctrl+V or v = paste",
    "  Del or d = delete   s = size of item   S = sizes of all   o = sort by size",
    "  m = new folder   i = info   r = refresh   Esc = back", "",
    "Screenshot:   press PrtSc on any screen. Some keyboards send nothing for PrtSc",
    "              on this console - then press F12, which does the same.",
    "              A short message appears in the bottom-right corner. The HTML file is saved",
    "              in the \"screenshot\" folder inside the log folder (see Console log & screenshot).", "",
    "Switch screens: Ctrl+Alt+F1..F8.  Ctrl+Alt+F3 is a normal login console.",
    "Internal tool log: /var/log/llr/llr.log",
    "User logs: the folder set in the GUI Log tab (default is the Offline backup folder).",
    "Log every move (off by default) writes each choice without asking for a password.",
]


def about_lines():
    return [
        "LOGIN LOOP RECOVERY  v" + C.VERSION, "",
        "A recovery console for Linux login loops, for example when",
        "the disk is full. It runs on its own text screen (Ctrl+Alt+F8).",
        "The normal login console (Ctrl+Alt+F3) always stays available.", "",
        "What it does",
        "  Diagnose common login-loop causes, scan and repair drives,",
        "  run ready-made fix commands, browse and clean files, and free",
        "  the reserved disk space so you can log in again.",
        "  Nothing runs by itself; changes need the admin password.", "",
        "Where things are kept",
        "  Settings:     " + C.CONFIG_PATH,
        "  Internal log: " + os.path.join(C.LOG_DIR, "llr.log"),
        "  Logs and screenshots: the log folder chosen in the GUI",
        "  (Log & Screenshot tab).", "",
        "Screenshots",
        "  PrtSc (or F12) saves the screen as an HTML page that opens",
        "  in a web browser. It shows everything on the screen,",
        "  including command output. Password boxes show only stars.",
    ]


class Quit(Exception):
    pass


COLOR_IDS = {name: i for i, name in enumerate(C.COLOR_NAMES)}


class Theme:
    def __init__(self, cfg):
        self.attrs = {}
        if not curses.has_colors():
            self.attrs = {"normal": 0, "select": curses.A_REVERSE, "title": curses.A_BOLD,
                          "hint": curses.A_REVERSE, "key": curses.A_REVERSE | curses.A_BOLD,
                          "ok": 0, "warn": curses.A_BOLD,
                          "bad": curses.A_BOLD | curses.A_REVERSE, "dim": curses.A_DIM,
                          "dir": curses.A_BOLD}
            return
        curses.start_color()
        spec = C.effective_theme(cfg)
        for i, role in enumerate(C.THEME_ROLES, 1):
            fgs, bg = spec[role].split(":")
            fg = fgs.split("+")[0]
            curses.init_pair(i, COLOR_IDS[fg], COLOR_IDS[bg])
            self.attrs[role] = curses.color_pair(i) | (curses.A_BOLD if fgs.endswith("+bold") else 0)


def pack_hints(hints, width):
    lines, cur, w = [], [], 0
    for k, label in hints:
        seg = len(k) + 2 + len(label) + 1
        if cur and w + seg > width:
            lines.append(cur)
            cur, w = [], 0
        cur.append((k, label))
        w += seg
    if cur:
        lines.append(cur)
    return lines or [[]]


def _trunc(text, n):
    """Cut a long text to n columns and show that something is missing: 'start of the na...'."""
    if n <= 0:
        return ""
    return text if len(text) <= n else (text[: max(0, n - 3)] + "..." if n > 3 else text[:n])


class Ui:
    def __init__(self, scr, cfg, env):
        self.scr, self.cfg, self.env = scr, cfg, env
        curses.raw()
        curses.noecho()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        scr.keypad(True)
        self.theme = Theme(cfg)
        self.main = (0, 0, 24, 80)
        self.toast = None  # (window, until) : short message in the bottom-right corner

    def retheme(self):
        self.theme = Theme(self.cfg)

    # ---------------------------------------------------------- alignment
    # Alignment moves the WHOLE box (border + title + text) left / centre / right.
    # Text inside a box is always written left to right.
    def align(self):
        a = self.cfg.get("align", "start")
        return a if a in C.ALIGNS else "start"

    def _box_x(self, rx, rw, bw):
        a = self.align()
        if a == "end":
            x = rx + rw - bw - 1
        elif a == "center":
            x = rx + (rw - bw) // 2
        else:
            x = rx + 1
        return max(rx, x)

    def avail_width(self):
        """Widest text a child command can print inside the biggest possible box."""
        H, W = self.scr.getmaxyx()
        if self.cfg.get("hint_pos", "bottom") == "side" and W >= 70:
            W -= 26
        return max(20, W - 4)

    def A(self, role):
        return self.theme.attrs.get(role or "normal", 0)

    # ------------------------------------------------------------- input
    def getkey(self, win=None, timeout=-1):
        w = win or self.scr
        end = None if timeout < 0 else time.time() + timeout / 1000.0
        while True:
            if self.toast and time.time() >= self.toast[1]:
                self._toast_clear(win)
            w.noutrefresh()
            if self.toast:
                self.toast[0].touchwin()
                self.toast[0].noutrefresh()
            curses.doupdate()
            ms = -1 if end is None else max(0, int((end - time.time()) * 1000))
            if self.toast:
                left = max(1, int((self.toast[1] - time.time()) * 1000) + 1)
                ms = left if ms < 0 else min(ms, left)
            w.timeout(ms)
            try:
                k = w.get_wch()
            except curses.error:
                k = None
            except KeyboardInterrupt:
                return 3
            if k is None:
                if end is not None and time.time() >= end:
                    return None
                continue
            if k in SHOT_KEYS:
                self.screenshot(win)
                continue
            if isinstance(k, str):
                o = ord(k)
                return o if (o < 32 or o == 127) else k
            return k

    # ------------------------------------------------------- screenshot
    def _toast_show(self, text, role):
        H, W = self.scr.getmaxyx()
        text = (" " + text + " ")[: max(4, W - 2)]
        try:
            tw = curses.newwin(1, len(text), H - 1, max(0, W - len(text) - 1))
            tw.bkgd(" ", self.A(role) | curses.A_BOLD)
            tw.erase()
            try:
                tw.addstr(0, 0, text)
            except curses.error:
                pass
            self.toast = (tw, time.time() + 3.0)
        except curses.error:
            self.toast = None

    def _toast_clear(self, win=None):
        self.toast = None
        self.scr.touchwin()
        self.scr.noutrefresh()
        if win is not None:
            win.touchwin()
            win.noutrefresh()
        curses.doupdate()

    def _grab(self, win=None):
        """Every cell of the screen as (char, fg, bg). A dialog window is laid on top."""
        H, W = self.scr.getmaxyx()
        cells = {}

        def read(window, oy, ox):
            wh, ww = window.getmaxyx()
            for y in range(wh):
                for x in range(ww):
                    if oy + y >= H or ox + x >= W:
                        continue
                    try:
                        v = window.inch(y, x)
                    except curses.error:
                        continue
                    ch = chr(v & curses.A_CHARTEXT)
                    if v & curses.A_ALTCHARSET:
                        ch = ACS_TEXT.get(ch, ch)
                    fg, bg = 7, 0
                    if curses.has_colors():
                        try:
                            fg, bg = curses.pair_content(curses.pair_number(v))
                        except curses.error:
                            pass
                        if curses.pair_number(v) == 0:
                            fg, bg = 7, 0
                    if v & curses.A_REVERSE:
                        fg, bg = bg, fg
                    if v & curses.A_BOLD and fg < 8:
                        fg += 8
                    cells[(oy + y, ox + x)] = (ch if ch >= " " else " ", fg, bg & 7)

        read(self.scr, 0, 0)
        if win is not None:
            by, bx = win.getbegyx()
            read(win, by, bx)
        return H, W, cells

    def screen_html(self, win=None):
        """The screen as one small, self-contained HTML page (colours kept, text selectable)."""
        import html as _h
        H, W, cells = self._grab(win)
        rows = []
        for y in range(H):
            parts, run, key = [], [], None
            for x in range(W):
                ch, fg, bg = cells.get((y, x), (" ", 7, 0))
                if (fg, bg) != key:
                    if run:
                        parts.append('<span class="f%d b%d">%s</span>' % (key[0], key[1], _h.escape("".join(run))))
                    run, key = [], (fg, bg)
                run.append(ch)
            if run:
                parts.append('<span class="f%d b%d">%s</span>' % (key[0], key[1], _h.escape("".join(run))))
            rows.append("".join(parts))
        css = "".join(".f%d{color:%s}" % (i, c) for i, c in enumerate(PALETTE))
        css += "".join(".b%d{background:%s}" % (i, c) for i, c in enumerate(PALETTE[:8]))
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        return ('<!DOCTYPE html>\n<html><head><meta charset="utf-8">\n'
                '<title>Login Loop Recovery v%s - screenshot %s</title>\n'
                '<style>body{margin:0;padding:18px;background:#1b1b1b;color:#ccc;font-family:sans-serif}'
                '.cap{font-size:13px;margin:0 0 10px 2px;color:#9a9a9a}'
                'pre{margin:0;display:inline-block;padding:6px;background:#000;border-radius:6px;'
                'font:16px/1.0 "DejaVu Sans Mono","Liberation Mono",Consolas,Menlo,monospace;'
                'box-shadow:0 2px 14px #0008}%s</style></head><body>\n'
                '<div class="cap">Login Loop Recovery v%s &middot; screenshot %s &middot; %dx%d</div>\n'
                '<pre>%s</pre>\n</body></html>\n') % (
            C.VERSION, stamp, css, C.VERSION, stamp, W, H, "\n".join(rows))

    def screenshot(self, win=None):
        try:
            ok, info = userlog.save_screenshot(self.cfg, self.screen_html(win))
        except Exception as e:  # a screenshot must never crash the console
            ok, info = False, repr(e)
        if ok:
            C.log_event("screenshot", path=info)
            name = os.path.basename(info)
            self._toast_show("Screenshot saved: " + name[:-5], "ok")
        else:
            C.log_event("screenshot_failed", err=info)
            self._toast_show("Screenshot NOT saved: " + (info or "")[:60], "bad")

    # ------------------------------------------------------------ drawing
    def _abs(self, y, x, s, role, w=None):
        H, W = self.scr.getmaxyx()
        if y < 0 or y >= H or x >= W:
            return
        n = (W - x) if w is None else min(w, W - x)
        try:
            self.scr.addnstr(y, x, s, n, self.A(role))
        except curses.error:
            pass

    def _ch(self, y, x, ch):
        try:
            self.scr.addch(y, x, ch, self.A("normal"))
        except curses.error:
            pass

    def _hline(self, y, x, n):
        try:
            self.scr.hline(y, x, curses.ACS_HLINE | self.A("normal"), n)
        except curses.error:
            pass

    def _draw_box(self, y, x, h, w, title):
        """Border with the title sitting in the top line."""
        self._ch(y, x, curses.ACS_ULCORNER)
        self._hline(y, x + 1, w - 2)
        self._ch(y, x + w - 1, curses.ACS_URCORNER)
        self._ch(y + h - 1, x, curses.ACS_LLCORNER)
        self._hline(y + h - 1, x + 1, w - 2)
        self._ch(y + h - 1, x + w - 1, curses.ACS_LRCORNER)
        for r in range(1, h - 1):
            self._ch(y + r, x, curses.ACS_VLINE)
            self._ch(y + r, x + w - 1, curses.ACS_VLINE)
        room = w - 6
        if room > 0 and title:
            t = title if len(title) <= room else "..." + title[-(room - 3):] if room > 3 else title[-room:]
            self._abs(y, x + 2, " " + t + " ", "title", w - 4)

    def sep(self, r):
        """A horizontal divider across the inside of the box at content row r."""
        y0, x0, h, mw = self.main
        if r < 0 or r >= h:
            return
        self._ch(y0 + r, x0 - 1, curses.ACS_LTEE)
        self._hline(y0 + r, x0, mw)
        self._ch(y0 + r, x0 + mw, curses.ACS_RTEE)

    def corner(self, text):
        """Small note in the bottom border, e.g. a scroll position."""
        y0, x0, h, mw = self.main
        if len(text) < mw - 2:
            self._abs(y0 + h, x0 + mw - len(text) - 1, text, "normal")

    def text(self, r, c, s, role="normal", w=None, raw=False):
        """Draw one line of text inside the current box, left to right."""
        y0, x0, h, mw = self.main
        if r < 0 or r >= h or c >= mw:
            return
        n = (mw - c) if w is None else min(w, mw - c)
        try:
            self.scr.addnstr(y0 + r, x0 + c, s, n, self.A(role))
        except curses.error:
            pass

    def frame(self, title, hints, cw=0, ch=0, hold=None, minw=None, minh=None):
        """Draw the key-hint bar and one bordered box that holds the whole screen.
        cw = wanted inner width; ch = wanted inner height (a number, or a function of the
        final inner width). hold = [w, h] list owned by the caller: the box then never shrinks.
        Returns the number of content rows inside the box (rows 0..N-1)."""
        scr = self.scr
        scr.bkgd(" ", self.A("normal"))
        scr.erase()
        H, W = scr.getmaxyx()
        pos = self.cfg.get("hint_pos", "bottom")
        if pos == "side" and W >= 70:
            sw = 26
            region = (0, 0, H, W - sw)
            hy, hx, hh, hw = 0, W - sw, H, sw
            lines = [[h] for h in hints]
            for r in range(hh):
                self._abs(hy + r, hx, " " * hw, "hint")
            self._abs(hy, hx, " Keys".ljust(hw), "title")
            start = 1
        else:
            lines = pack_hints(hints, W)
            hh = min(len(lines), max(1, H // 3))
            if pos == "top":
                region = (hh, 0, H - hh, W)
                hy = 0
            else:
                region = (0, 0, H - hh, W)
                hy = H - hh
            hx, hw = 0, W
            for r in range(hh):
                self._abs(hy + r, 0, " " * W, "hint")
            start = 0
        for i, line in enumerate(lines[: max(0, hh - start)]):
            x = hx
            if pos != "side" or W < 70:
                lw = sum(len(k) + 2 + len(label) + 1 for k, label in line)
                if self.align() == "end":
                    x = max(hx, hx + hw - lw)
                elif self.align() == "center":
                    x = max(hx, hx + (hw - lw) // 2)
            for k, label in line:
                self._abs(hy + start + i, x, " " + k + " ", "key")
                x += len(k) + 2
                self._abs(hy + start + i, x, label + " ", "hint")
                x += len(label) + 1
        ry, rx, rh, rw = region
        max_w, max_h = max(8, rw - 4), max(3, rh - 2)
        w = max(cw, min(len(title) + 4, 44), MIN_W if minw is None else minw)
        if hold is not None:
            w = max(w, hold[0])
            hold[0] = w
        w = min(w, max_w)
        h = ch(w) if callable(ch) else ch
        h = max(h, MIN_H if minh is None else minh)
        if hold is not None:
            h = max(h, hold[1])
            hold[1] = h
        h = min(h, max_h)
        bw, bh = w + 2, h + 2
        bx, by = self._box_x(rx, rw, bw), ry
        self._draw_box(by, bx, bh, bw, title)
        self.main = (by + 1, bx + 1, h, w)
        return h

    def dialog_win(self, title, lines, footer="", role="normal", minw=0):
        self.scr.refresh()
        H, W = self.scr.getmaxyx()
        longest = max([len(l) for l in lines] + [len(footer)])
        width = max(34, minw, len(title) + 6, longest + 4)
        width = min(width, max(20, W - 2))
        wrapped = []
        for l in lines:
            wrapped += textwrap.wrap(l, width - 4, replace_whitespace=False,
                                     drop_whitespace=False) or [""]
        wrapped = wrapped[: max(1, H - 6)]
        h = len(wrapped) + 4
        a = self.align()
        left = 1 if a == "start" else (W - width - 1 if a == "end" else (W - width) // 2)
        win = curses.newwin(h, min(width, W), max(0, (H - h) // 2), max(0, left))
        win.keypad(True)
        body = {"normal": "hint", "ok": "hint", "warn": "warn", "bad": "bad"}.get(role, "hint")
        win.bkgd(" ", self.A(body))
        win.erase()
        win.border()
        try:
            win.addnstr(0, 2, " " + title + " ", width - 4, self.A("title") | curses.A_REVERSE
                        if body == "hint" else self.A(body) | curses.A_BOLD)
            for i, l in enumerate(wrapped):
                win.addnstr(1 + i, 2, l, width - 4)
            win.addnstr(h - 2, 2, footer, width - 4, curses.A_BOLD)
        except curses.error:
            pass
        win.refresh()
        return win

    def box(self, title, lines):
        self.dialog_win(title, lines)

    def alert(self, title, lines, role="normal"):
        win = self.dialog_win(title, lines, "Press any key", role)
        while self.getkey(win) is None:
            pass

    def confirm(self, title, lines, role="normal", yes="Enter = Yes", no="Esc = No"):
        win = self.dialog_win(title, lines, yes + "     " + no, role)
        while True:
            k = self.getkey(win)
            if k in ENTER:
                return True
            if k == ESC or k in ("n", "N"):
                return False

    def ask(self, title, lines, secret=False, initial="", prompt="> "):
        buf = list(initial)
        minw = 0
        while True:
            shown = ("*" * len(buf)) if secret else "".join(buf)
            win = self.dialog_win(title, list(lines) + ["", prompt + shown + "_"],
                                  "Enter = OK     Esc = Cancel", minw=minw)
            minw = max(minw, win.getmaxyx()[1])
            k = self.getkey(win)
            if k is None:
                continue
            if k in ENTER:
                return "".join(buf)
            if k == ESC:
                return None
            if k in BACK:
                buf = buf[:-1]
            elif isinstance(k, str):
                buf.append(k)

    def confirm_typed(self, title, lines, word):
        while True:
            val = self.ask(title, list(lines) + ["", "Type %s and press Enter to continue." % word])
            if val is None:
                return False
            if val == word:
                return True

    # --------------------------------------------------------------- menu
    def menu(self, title, items, hints=None, start=0, header=None, detail=None):
        n = len(items)
        sel = min(start, max(0, n - 1))
        top = 0
        hints = hints or [("Up/Down", "Move"), ("Enter", "Select"), ("Esc", "Back")]
        hdr_raw = list(header or [])
        det_all = [list(detail(k)) for k in range(n)] if (detail and n) else []
        items_w = (max(len(l) for l, _ in items) + 4) if n else 0
        det_w = max([len(l) for d in det_all for l in d] + [0])
        hdr_w = max([len(h) for h in hdr_raw] + [0]) + 1
        want_w = max(items_w, min(det_w + 2, 56), min(hdr_w, 64))

        def wrap_all(lines, width):
            out = []
            for l in lines:
                out += textwrap.wrap(l, max(10, width)) or [""]
            return out

        def det_rows(width):
            return min(4, max([len(wrap_all(d, width - 2)) for d in det_all] + [0]))

        def want_h(iw):
            hl = len(wrap_all(hdr_raw, iw - 1))
            dl = det_rows(iw)
            return hl + (1 if hl else 0) + n + ((1 + dl) if dl else 0)

        while True:
            rows = self.frame(title, hints, cw=want_w, ch=want_h)
            mw = self.main[3]
            hdr = wrap_all(hdr_raw, mw - 1)
            dl = det_rows(mw)
            r = 0
            for h in hdr:
                self.text(r, 0, " " + h, "dim")
                r += 1
            if hdr:
                self.sep(r)
                r += 1
            first = r
            avail = max(1, rows - first - ((1 + dl) if dl else 0))
            if sel < top:
                top = sel
            if sel >= top + avail:
                top = sel - avail + 1
            for i in range(avail):
                idx = top + i
                if idx >= n:
                    break
                label, role = items[idx]
                label = _trunc(label, mw - 3)
                if idx == sel:
                    self.text(first + i, 0, (" > " + label).ljust(mw), "select")
                else:
                    self.text(first + i, 0, "   " + label, role or "normal")
            if dl and n:
                self.sep(rows - dl - 1)
                for j, l in enumerate(wrap_all(det_all[sel], mw - 2)[:dl]):
                    self.text(rows - dl + j, 1, l, "normal")
            if n > avail:
                self.corner(" %d/%d " % (sel + 1, n))
            k = self.getkey()
            if k is None or k == curses.KEY_RESIZE:
                continue
            if k == curses.KEY_UP and n:
                sel = (sel - 1) % n
            elif k == curses.KEY_DOWN and n:
                sel = (sel + 1) % n
            elif k == curses.KEY_PPAGE:
                sel = max(0, sel - avail)
            elif k == curses.KEY_NPAGE:
                sel = min(n - 1, sel + avail)
            elif k == curses.KEY_HOME:
                sel = 0
            elif k == curses.KEY_END:
                sel = max(0, n - 1)
            elif k in ENTER and n:
                return sel
            elif k == ESC or k in ("q", "Q"):
                return None

    def pager(self, title, lines):
        top = 0
        want_w = max([len(l) for l in lines] + [0]) + 2
        st = {"wrapped": []}

        def want_h(iw):
            w = []
            for l in lines:
                w += textwrap.wrap(l, max(10, iw - 2), replace_whitespace=False,
                                   drop_whitespace=False) or [""]
            st["wrapped"] = w
            return len(w)

        while True:
            rows = self.frame(title, [("Up/Down", "Scroll"), ("Esc", "Back")], cw=want_w, ch=want_h)
            wrapped = st["wrapped"]
            top = max(0, min(top, max(0, len(wrapped) - rows)))
            for i in range(rows):
                if top + i < len(wrapped):
                    self.text(i, 1, wrapped[top + i])
            if len(wrapped) > rows:
                self.corner(" %d/%d " % (min(len(wrapped), top + rows), len(wrapped)))
            k = self.getkey()
            if k == curses.KEY_UP:
                top -= 1
            elif k == curses.KEY_DOWN:
                top += 1
            elif k == curses.KEY_PPAGE:
                top -= rows
            elif k == curses.KEY_NPAGE:
                top += rows
            elif k == ESC or k in ("q", "Q") or k in ENTER:
                return


def key_to_bytes(k):
    if isinstance(k, str):
        return k.encode()
    if k in ENTER:
        return b"\r"
    if k in BACK:
        return b"\x7f"
    if isinstance(k, int) and 1 <= k < 32 and k != ESC:
        return bytes([k])
    return b""


YN_RE = re.compile(r"[\[\(]\s*(y|yes)\s*/\s*(n|no)\s*[\]\)]", re.I)
PW_RE = re.compile(r"password[^:]*:\s*$", re.I)


class App:
    def __init__(self, scr):
        self.cfg = C.load_config()
        self.env = C.detect_env()
        self.ui = Ui(scr, self.cfg, self.env)
        self.book = commandbook.applicable(commandbook.load(), self.env)
        self.clip = None
        self.msg = ""

    # ------------------------------------------------------------ helpers
    def safe(self, fn, *a):
        try:
            return fn(*a)
        except Quit:
            raise
        except Exception as e:  # never crash the recovery console
            C.log_event("error", where=getattr(fn, "__name__", "?"), err=repr(e))
            self.ui.alert("Unexpected error", [repr(e)], "bad")

    def reload_cfg(self):
        """The tty8 console runs for a long time; pick up what the GUI saved since it started."""
        if not os.path.exists(C.CONFIG_PATH):
            return
        old = dict(self.cfg)
        new = C.load_config()
        self.cfg.clear()
        self.cfg.update(new)
        if (old.get("theme"), old.get("custom_theme")) != (new.get("theme"), new.get("custom_theme")):
            self.ui.retheme()
        if old.get("font_size") != new.get("font_size"):
            C.apply_font(new.get("font_size", "default"))

    def save_config(self):
        if os.geteuid() != 0:
            self.ui.alert("Not saved", ["Only root can save settings."], "warn")
            return False
        try:
            C.write_json_atomic(C.CONFIG_PATH, self.cfg)
            return True
        except OSError as e:
            self.ui.alert("Not saved", [str(e)], "bad")
            return False

    def require_admin(self, reason):
        """Ask for an admin password. Returns (user, password) or None."""
        ui = self.ui
        if os.geteuid() != 0:
            pw = ui.ask("sudo password", [reason], secret=True)
            if pw is None:
                return None
            if auth.verify_admin(None, pw):
                return ("", pw)
            ui.alert("Wrong password", ["sudo did not accept the password."], "bad")
            return None
        users = C.admin_users()
        if not users:
            ui.alert("No admin account", ["No regular user with sudo/wheel/admin rights was found."], "bad")
            return None
        user = users[0]
        if len(users) > 1:
            k = ui.menu("Which admin account?", [(u, None) for u in users])
            if k is None:
                return None
            user = users[k]
        for _ in range(3):
            pw = ui.ask("Admin password", [reason, "Account: " + user], secret=True)
            if pw is None:
                return None
            if auth.verify_admin(user, pw):
                C.log_event("auth", user=user, reason=reason, ok=True)
                return (user, pw)
            C.log_event("auth", user=user, reason=reason, ok=False)
            ui.alert("Wrong password", ["Try again."], "bad")
        return None

    def note(self, action, detail=""):
        """Record a TUI choice when Log every move is on. Never prompts, never stores a password."""
        userlog.append_move(self.cfg, action, detail)

    def choose_user(self):
        users = C.human_users()
        if not users:
            self.ui.alert("No user found", ["No regular user accounts were found."], "bad")
            return None
        if len(users) == 1:
            return users[0]
        k = self.ui.menu("Which user?", [(p.pw_name, None) for p in users])
        return None if k is None else users[k]

    @staticmethod
    def entry_label(e):
        return "[%s] %s%s" % (e["risk"].upper()[:3], e["title"], "" if e.get("verified") else "  (unverified)")

    # ---------------------------------------------------------- home menu
    def home(self):
        ui = self.ui
        sel = 0
        while True:
            self.reload_cfg()
            base = [("Diagnose", "scan for common login-loop causes", None),
                    ("Command list", "ready-made fix commands, reserve space and tool log", None),
                    ("Chkdsk", "check one drive; repair only after a second Yes", None),
                    ("Files", "browse drives, copy, move, delete", None)]
            keys = ["diag", "book", "chkdsk", "files"]
            if self.cfg.get("advanced_mode"):
                base.append(("Shell", "advanced mode: raw keyboard input", "warn"))
                keys.append("shell")
            base += [("Console log & screenshot", "view saved logs and screenshots", None),
                     ("System info", "distro, kernel, display manager, disk and memory", None),
                     ("Settings", "theme, box alignment, font size, advanced mode", None),
                     ("Help", "how this recovery console works", None),
                     ("Back to lock screen", "switch to the login screen (Ctrl+Alt+F7)", None),
                     ("Restart console", "restart this recovery console", None)]
            keys += ["log", "sysinfo", "settings", "help", "lock", "restart"]
            notes = [nt for _, nt, _ in base]
            items = [(lb, ro) for lb, _, ro in base]
            e = self.env
            header = ["%s | package manager: %s | display manager: %s | %s" % (
                e["pretty"], e["pm"], e["dm"], "root" if e["root"] else "not root")]
            i = ui.menu("Login Loop Recovery v" + C.VERSION, items, header=header, start=sel,
                        detail=lambda k: [notes[k]],
                        hints=[("Up/Down", "Move"), ("Enter", "Select"), ("Esc", "Lock screen")])
            if i is None:
                self.lock_screen()
                continue
            sel = i
            self.note("menu", keys[i])
            if keys[i] == "lock":
                self.lock_screen()
            elif keys[i] == "restart":
                return "restart"
            else:
                self.safe(getattr(self, "screen_" + keys[i]))

    def lock_screen(self):
        """Switch to the login screen (VT 7). This console keeps running on its own VT."""
        try:
            subprocess.run(["chvt", "7"], check=True, timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            self.ui.alert("Could not switch", ["Press Ctrl+Alt+F7 to reach the login screen."], "warn")

    def screen_sysinfo(self):
        if not self.require_admin("Open System info"):
            return
        self.ui.pager("System info", logo_lines(self.env) + [""] + system_info_lines(self.env, self.cfg))

    # ----------------------------------------------------------- diagnose
    def screen_diag(self):
        ui = self.ui
        _path, err = userlog.availability(self.cfg)
        if err:
            ui.alert("Logging directory is not available", [
                "Diagnosis will still run.",
                "No diagnose log will be written."])
        if not ui.confirm("Run diagnostics", [
                "The scan only READS system state (disk space, permissions, services,",
                "and a safe chkdsk of every connected drive).",
                "Nothing is changed and nothing is repaired.", "", "Start the scan?"],
                yes="Enter = Run scan"):
            self.note("diagnose", "cancelled")
            return
        ui.box("Scanning", ["Please wait...", "The disk check can take a few minutes."])
        checks = diagnose.run_all(self.env, self.cfg)
        C.log_event("diagnose", results={c.name: c.status for c in checks})
        for c in checks:
            self.note("diagnose", "%s = %s | %s" % (c.name, c.status, (c.detail or "")[:160]))
        ok, info = userlog.save_diagnose(self.cfg, checks, self.env)
        if ok:
            self.note("diagnose", "saved " + os.path.basename(info))
        elif not err:
            if userlog.availability(self.cfg)[1]:
                ui.alert("Logging directory is not available", [
                    "The scan finished.",
                    "The diagnose log was not written."])
            else:
                ui.alert("Log not written", [str(info)], "warn")
        tags = {"ok": ("[OK]", "ok"), "warn": ("[!!]", "warn"), "fail": ("[XX]", "bad"),
                "info": ("[--]", "dim")}
        sel = 0
        while True:
            items = [("%s %s" % (tags[c.status][0], c.name), tags[c.status][1]) for c in checks]
            i = ui.menu("Diagnose results", items, start=sel,
                        detail=lambda k: [checks[k].detail], hints=[
                ("Up/Down", "Move"), ("Enter", "Details / fixes"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            self.note("diagnose", "open " + checks[i].name)
            self.diag_detail(checks[i])

    def screen_log(self):
        ui = self.ui
        directory, err = userlog.availability(self.cfg)
        if err:
            ui.alert("Logging directory is not available", [
                "Connect the drive, or choose the folder in the GUI Log & Screenshot tab."])
            return
        sel = 0
        while True:
            logs = userlog.list_logs(directory)
            shots = userlog.list_shots(directory)
            i = ui.menu("Console log & screenshot", [("Logs  (%d)" % len(logs), None),
                                     ("Screenshots  (%d)" % len(shots), None)], start=sel,
                        detail=lambda k: [["Diagnose and activity logs.", directory],
                                          ["Saved with PrtSc (or F12) on any screen.",
                                           userlog.shot_dir(directory)]][k],
                        hints=[("Up/Down", "Move"), ("Enter", "Open"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            if i == 0:
                self._log_files(directory, logs)
            else:
                self._shot_files(directory, shots)

    def _log_files(self, directory, found):
        ui = self.ui
        if not found:
            ui.alert("Log", ["No logs in:", directory])
            return
        labels = [("%s  %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                               os.path.basename(path)), None) for mtime, path in found]
        sel = 0
        while True:
            i = ui.menu("Logs", labels, start=sel, detail=lambda k: [found[k][1]],
                        hints=[("Up/Down", "Move"), ("Enter", "Open"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            _mtime, path = found[i]
            self.note("log", "open " + os.path.basename(path))
            try:
                lines = userlog.read_log(path)
            except OSError as e:
                ui.alert("Logging directory is not available", [str(e)])
                return
            ui.pager(os.path.basename(path), lines)

    def _shot_files(self, directory, found):
        ui = self.ui
        if not found:
            ui.alert("Screenshots", ["No screenshots yet.", "Press PrtSc (or F12) on any screen.",
                                     "Saved in: " + userlog.shot_dir(directory)])
            return
        labels = [(os.path.basename(path)[:-5], None) for _m, path in found]
        sel = 0
        while True:
            i = ui.menu("Screenshots", labels, start=sel, detail=lambda k: [found[k][1]],
                        hints=[("Up/Down", "Move"), ("Enter", "Info"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            path = found[i][1]
            try:
                size = C.human(os.path.getsize(path))
            except OSError:
                size = "?"
            ui.alert("Screenshot", [path, "", "Size: " + size,
                                    "It is an HTML page. Open it in a web browser", "after you log in."])

    def screen_chkdsk(self):
        """Drive list. After a scan or repair the list comes back, so another drive can be checked."""
        ui = self.ui
        sel = 0
        while True:
            found = files.drives()
            if not found:
                ui.alert("Chkdsk", ["No connected drives were found."], "warn")
                self.note("chkdsk", "no drives")
                return
            labels = []
            for d in found:
                labels.append(("%s  %s" % (d["path"], C.human(d["size"])), None))
            i = ui.menu("Chkdsk - connected drives", labels, start=min(sel, len(labels) - 1),
                        detail=lambda k: ["Type: %s" % found[k]["fstype"],
                                          "Where: %s" % (found[k]["mount"] or "not mounted"),
                                          "Press Enter to scan (read-only)."], hints=[
                ("Up/Down", "Move"), ("Enter", "Select"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            self.safe(self.chkdsk_drive, found[i])

    def chkdsk_drive(self, drive):
        ui = self.ui
        self.note("chkdsk", "select " + drive["path"])
        if not ui.confirm("Scan this drive?", [
                drive["path"],
                "Type: %s    Where: %s" % (drive["fstype"], drive["mount"] or "not mounted"),
                "",
                "This is a read-only scan. It does not repair anything.",
                "If no error is found, you will not be asked again.",
                "",
                "Start the scan?"], yes="Enter = Yes", no="Esc = No"):
            self.note("chkdsk", "scan declined " + drive["path"])
            return
        ui.box("Scanning", [drive["path"], "", "Please wait. A large drive can take several minutes."])
        try:
            result = disks.scan(drive)
        except Exception as e:
            ui.alert("Chkdsk", ["The scan failed:", str(e)], "bad")
            self.note("chkdsk", "scan error %s %s" % (drive["path"], e))
            return
        self.note("chkdsk", "scan %s errors=%s" % (drive["path"], "yes" if result.errors else "no"))
        if not result.errors:
            ui.alert("No disk errors", result.lines + ["", "No repair question: the scan found nothing to fix."], "ok")
            return
        if not ui.confirm("Errors found. Repair this disk?", result.lines + [
                "",
                "Repair can change data on this disk.",
                "The running system disk will be refused.",
                "An admin password is required.",
                "",
                "Repair now?"], "bad", yes="Enter = Yes", no="Esc = No"):
            self.note("chkdsk", "repair declined " + drive["path"])
            ui.alert("Not repaired", ["The disk was not changed."], "warn")
            return
        if not self.require_admin("Repair disk " + drive["path"]):
            self.note("chkdsk", "repair password cancelled " + drive["path"])
            return
        ui.box("Repairing", [drive["path"], "", "Please wait. Do not remove the drive."])
        try:
            ok, lines = disks.repair(drive)
        except Exception as e:
            ui.alert("Repair failed", [str(e)], "bad")
            self.note("chkdsk", "repair error %s %s" % (drive["path"], e))
            return
        self.note("chkdsk", "repair %s ok=%s" % (drive["path"], "yes" if ok else "no"))
        ui.alert("Repair finished" if ok else "Repair did not finish cleanly", lines,
                 "ok" if ok else "bad")

    def diag_detail(self, c):
        ui = self.ui
        role = {"ok": "ok", "warn": "warn", "fail": "bad"}.get(c.status, "normal")
        ui.alert(c.name, [c.detail], role)
        entries = [e for e in self.book if e["id"] in c.fix]
        if entries:
            j = ui.menu("Related commands: " + c.name,
                        [(self.entry_label(e), RISK_ROLE[e["risk"]]) for e in entries],
                        detail=lambda k: [entries[k]["explain"]])
            if j is not None:
                self.safe(self.run_book_command, entries[j])

    # -------------------------------------------------------- command book
    def screen_book(self):
        ui = self.ui
        ci = 0
        while True:
            self.reload_cfg()
            book = TOOL_ENTRIES + self.book
            cats = commandbook.categories(book)
            counts = {x: sum(1 for e in book if e["category"] == x) for x in cats}
            c = ui.menu("Command list", [(x, None) for x in cats], start=ci,
                        detail=lambda k: ["%d ready-made commands in this group." % counts[cats[k]]])
            if c is None:
                return
            ci = c
            entries = [e for e in book if e["category"] == cats[c]]
            ei = 0
            while True:
                j = ui.menu("Command list / " + cats[c],
                            [(self.entry_label(e), RISK_ROLE[e["risk"]]) for e in entries],
                            start=ei, detail=lambda k: [entries[k]["explain"]])
                if j is None:
                    break
                ei = j
                self.safe(self.run_book_entry, entries[j])

    def run_book_entry(self, e):
        action = e.get("action")
        if action == "release":
            self.release_reserve()
        elif action == "recreate":
            self.recreate_reserve()
        elif action == "log":
            self.ui.pager("Log", C.tail_log(200) or ["(log is empty)"])
        else:
            self.run_book_command(e)

    def release_reserve(self):
        ui = self.ui
        rsize = reserve.total_status(self.cfg)
        if not rsize:
            ui.alert("No reserve", ["There is no reserve file."])
            return
        if ui.confirm("Release reserve", [
                "Delete the reserve file and free %s?" % C.human(rsize),
                "You can recreate it later."], "warn"):
            try:
                freed = reserve.release_all(self.cfg)
                C.log_event("reserve_release", freed=freed)
                ui.alert("Done", ["Freed %s." % C.human(freed)], "ok")
            except (OSError, ValueError) as e:
                ui.alert("Failed", [str(e)], "bad")

    def recreate_reserve(self):
        ui = self.ui
        if self.require_admin("Recreate the reserve file"):
            try:
                got = sum(g for _, _, g in reserve.create_for_config(self.cfg))
                ui.alert("Done", ["Reserve is now %s." % C.human(got)], "ok")
            except (OSError, ValueError) as e:
                ui.alert("Failed", [str(e)], "bad")

    def run_book_command(self, e):
        ui = self.ui
        ctx = {}
        self.reload_cfg()
        need = commandbook.needs(e["cmd"])
        if need & {"user", "home"}:
            u = self.choose_user()
            if not u:
                return
            ctx["user"], ctx["home"] = u.pw_name, u.pw_dir
        if "backup_dir" in need:
            if not self.cfg.get("backup_dir"):
                ui.alert("Backup folder not set", [
                    "No offline backup folder is configured.",
                    "Create one with the GUI app (Backup tab) while the system still works."], "warn")
                return
            ctx["backup_dir"] = self.cfg["backup_dir"]
        if "lightdm_snippet" in need:
            import glob
            cands = ["/etc/lightdm/lightdm.conf"] if os.path.exists("/etc/lightdm/lightdm.conf") else []
            cands += sorted(glob.glob("/etc/lightdm/lightdm.conf.d/*.conf"))
            if not cands:
                ui.alert("Nothing to pick", ["No LightDM config files were found."], "warn")
                return
            k = ui.menu("Which LightDM config file?", [(p, None) for p in cands])
            if k is None:
                return
            ctx["lightdm_snippet"] = cands[k]
        if "session" in need:
            import glob
            names = sorted({os.path.basename(p)[:-8] for d in ("xsessions", "wayland-sessions")
                            for p in glob.glob("/usr/share/%s/*.desktop" % d)})
            if not names:
                ui.alert("No sessions", ["No desktop session files were found in",
                                         "/usr/share/xsessions or /usr/share/wayland-sessions."], "bad")
                return
            k = ui.menu("Which desktop session?", [(n, None) for n in names])
            if k is None:
                return
            ctx["session"] = names[k]
        cmd = commandbook.fill(e["cmd"], ctx)
        risk = e["risk"]
        lines = [e["explain"], "", "Command:", "  " + cmd, "",
                 "Risk: %s    Needs admin: %s" % (risk.upper(), "yes" if e["sudo"] else "no"),
                 "Status: " + ("tested" if e.get("verified") else "UNVERIFIED on real systems")]
        if risk == "red":
            ok = ui.confirm_typed("Run this command?", lines, "YES")
        else:
            ok = ui.confirm("Run this command?", lines, RISK_ROLE[risk], yes="Enter = Run")
        if not ok:
            return
        pw = None
        if e["sudo"]:
            got = self.require_admin("Run: " + e["title"])
            if not got:
                return
            pw = got[1]
        self.run_pane(e["title"], cmd, sudo=e["sudo"], password=pw)

    # ---------------------------------------------------------- run a command
    def run_pane(self, title, cmd, sudo=False, password=None):
        ui = self.ui
        H, W = ui.scr.getmaxyx()
        root = os.geteuid() == 0
        if sudo and not root:
            argv = ["sudo", "-S", "-p", "", "/bin/sh", "-c", cmd]
        else:
            argv = ["/bin/sh", "-c", cmd]
        run = PtyRun(argv, rows=max(10, H - 4), cols=max(40, ui.avail_width() - 2),
                     env={"TERM": "dumb", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PATH": PATH_ENV})
        tb = TermBuffer()
        if sudo and not root and password is not None:
            run.set_echo(False)
            run.write((password + "\n").encode())
        hold = [0, 0]
        scroll = 0
        last_data = time.time()
        answered = None
        rc = None
        stopping = False
        try:
            while True:
                got = run.read(0.0)
                if got:
                    tb.feed(got)
                    last_data = time.time()
                    scroll = 0
                if rc is None and (run.eof or run.poll() is not None):
                    # drain what is left
                    while True:
                        more = run.read(0.05)
                        if not more:
                            break
                        tb.feed(more)
                    for _ in range(40):
                        rc = run.poll()
                        if rc is not None:
                            break
                        time.sleep(0.05)
                    if rc is None:
                        rc = -1
                    C.log_event("run", title=title, cmd=cmd, rc=rc)
                finished = rc is not None
                if not finished and time.time() - last_data > 0.4 and tb.lines[-1]:
                    cur = tb.lines[-1]
                    key = (cur, len(tb.lines))
                    if key != answered:
                        if YN_RE.search(cur):
                            answered = key
                            yes = ui.confirm("The command asks a question", [cur.strip()],
                                             yes="Enter = Yes", no="Esc = No")
                            run.write(b"y\n" if yes else b"n\n")
                        elif PW_RE.search(cur):
                            answered = key
                            pw = ui.ask("The command asks for a password", [cur.strip()], secret=True)
                            if pw is None:
                                run.terminate()
                            else:
                                run.set_echo(False)
                                run.write((pw + "\n").encode())
                        last_data = time.time()
                hints = [("Up/Down", "Scroll"), ("PgUp/PgDn", "Page")]
                hints.append(("Enter/Esc", "Close") if finished else ("c", "Stop command"))
                out = list(tb.lines)
                while len(out) > 1 and not out[-1]:
                    out.pop()
                cl = []

                def want_h(iw):
                    cl[:] = textwrap.wrap("$ " + cmd, max(10, iw - 2), subsequent_indent="  ",
                                          break_long_words=True)[:3] or ["$"]
                    return len(cl) + len(out) + 3

                want_w = max([len(l) for l in out] + [min(len(cmd) + 4, 70)]) + 2
                rows = ui.frame(("Finished: " if finished else "Running: ") + title, hints,
                                cw=want_w, ch=want_h, hold=hold, minw=44, minh=8)
                for i, l in enumerate(cl):
                    ui.text(i, 1, l, "dim")
                ui.sep(len(cl))
                body = max(1, rows - len(cl) - 3)
                end = len(out) - scroll
                start = max(0, end - body)
                for i, l in enumerate(out[start:end]):
                    ui.text(len(cl) + 1 + i, 1, l)
                ui.sep(rows - 2)
                if finished:
                    ui.text(rows - 1, 0, (" Exit code %s " % rc).ljust(ui.main[3]), "ok" if rc == 0 else "bad")
                else:
                    ui.text(rows - 1, 1, "Running...", "dim")
                if scroll:
                    ui.corner(" up %d " % scroll)
                k = ui.getkey(timeout=60)
                if k == curses.KEY_UP:
                    scroll = min(scroll + 1, max(0, len(out) - 1))
                elif k == curses.KEY_DOWN:
                    scroll = max(0, scroll - 1)
                elif k == curses.KEY_PPAGE:
                    scroll = min(scroll + body, max(0, len(out) - 1))
                elif k == curses.KEY_NPAGE:
                    scroll = max(0, scroll - body)
                elif finished and (k in ENTER or k == ESC or k in ("q", "Q")):
                    self.note("command", "%s exit %s" % (title, rc))
                    return rc
                elif not finished and (k in ("c", "C", ESC) or k == 3) and not stopping:
                    if ui.confirm("Stop the command?", ["Send an interrupt to the running command?"], "warn"):
                        stopping = True
                        run.terminate()
        finally:
            run.close()

    # ---------------------------------------------------------------- files
    def screen_files(self):
        ui = self.ui
        if os.geteuid() == 0 and self.cfg.get("require_auth_for_files", True):
            if not self.require_admin("Browse files (shows every user's files)"):
                return
        sel = 0
        while True:
            items, targets = [], []
            items.append(("/      Root filesystem   %s free" % C.human(files.fs_free("/")), None))
            targets.append(("path", "/"))
            try:
                if os.stat("/home").st_dev != os.stat("/").st_dev:
                    items.append(("/home  separate partition   %s free" % C.human(files.fs_free("/home")), None))
                    targets.append(("path", "/home"))
            except OSError:
                pass
            for d in files.drives():
                if d["mount"] in ("/", "/home"):
                    continue
                label = "%s  %s %s %s%s" % (d["path"], C.human(d["size"]), d["fstype"], d["label"],
                                          "  (removable)" if d["removable"] else "")
                if d["mount"]:
                    items.append((label + "  -> " + d["mount"], None))
                    targets.append(("path", d["mount"]))
                else:
                    items.append((label + "  (not mounted: Enter to mount)", "dim"))
                    targets.append(("mount", d["path"]))
            i = ui.menu("Files - choose a location", items, start=sel,
                        detail=lambda k: ["Opens: " + targets[k][1],
                                          "Enter = open (mount first if needed)."], hints=[
                ("Up/Down", "Move"), ("Enter", "Open"), ("Esc", "Back")])
            if i is None:
                return
            sel = i
            kind, val = targets[i]
            if kind == "mount":
                ok, res = files.mount_dev(val)
                C.log_event("mount", dev=val, ok=ok, result=res)
                self.note("files", "mount %s ok=%s" % (val, "yes" if ok else "no"))
                if not ok:
                    ui.alert("Mount failed", [res], "bad")
                    continue
                val = res
            self.note("files", "open " + val)
            self.safe(self.browse, val)

    def browse(self, start):
        ui = self.ui
        cwd = os.path.realpath(start)
        sel = top = 0
        marks, sizes = set(), {}
        sort = "name"
        hints = [("Up/Dn", "Move"), ("Enter", "Open"), ("Bksp", "Parent"), ("^C", "Copy"),
                 ("^X", "Cut"), ("^V", "Paste"), ("Del", "Delete"), ("Space", "Mark"),
                 ("s/S", "Sizes"), ("o", "Sort"), ("m", "Mkdir"), ("i", "Info"), ("Esc", "Back")]
        entries = None
        while True:
            if entries is None:
                try:
                    entries = files.list_dir(cwd)
                except OSError as e:
                    ui.alert("Cannot open folder", [cwd, str(e)], "bad")
                    if cwd == "/" or cwd == os.path.realpath(start):
                        return
                    cwd = os.path.dirname(cwd)
                    continue
                if sort == "size":
                    entries.sort(key=lambda x: -(sizes.get(x["path"], (-1, 0))[0]))
                sel = min(sel, max(0, len(entries) - 1))
            clip = ("%s %d" % (self.clip[0], len(self.clip[1]))) if self.clip else "empty"
            info = " Free: %s  Items: %d  Marked: %d  Clipboard: %s" % (
                C.human(files.fs_free(cwd)), len(entries), len(marks), clip)
            names_w = max([len(en["name"]) + 4 for en in entries] + [0]) + 12
            rows = ui.frame(cwd, hints, cw=max(names_w, len(info) + 1), ch=len(entries) + 3)
            mw = ui.main[3]
            ui.text(0, 0, info, "dim")
            ui.sep(1)
            avail = max(1, rows - 3)
            if sel < top:
                top = sel
            if sel >= top + avail:
                top = sel - avail + 1
            for i in range(avail):
                idx = top + i
                if idx >= len(entries):
                    break
                en = entries[idx]
                z, _ = files.zone(en["path"])
                role = "bad" if z == 2 else ("warn" if z == 1 else ("dir" if en["is_dir"] else "normal"))
                sz = sizes.get(en["path"])
                szs = ("%s%s" % (C.human(sz[0]), "+" if sz[1] else "")) if sz else (
                    "<dir>" if en["is_dir"] else C.human(en["size"]))
                name = en["name"] + ("/" if en["is_dir"] else ("@" if en["is_link"] else ""))
                line = "%s %s" % ("*" if en["path"] in marks else " ", name)
                ui.text(2 + i, 0, self._file_row(line, szs, mw), "select" if idx == sel else role)
            if len(entries) > avail:
                ui.corner(" %d/%d " % (sel + 1, len(entries)))
            if entries:
                z, why = files.zone(entries[sel]["path"])
                if self.msg:
                    ui.text(rows - 1, 0, " " + self.msg, "ok")
                    self.msg = ""
                elif z:
                    ui.text(rows - 1, 0, (" CAUTION: " + why)[:mw], "bad" if z == 2 else "warn")
            k = ui.getkey()
            if k is None or k == curses.KEY_RESIZE:
                continue
            cur = entries[sel] if entries else None
            if k == curses.KEY_UP and entries:
                sel = max(0, sel - 1)
            elif k == curses.KEY_DOWN and entries:
                sel = min(len(entries) - 1, sel + 1)
            elif k == curses.KEY_PPAGE:
                sel = max(0, sel - avail)
            elif k == curses.KEY_NPAGE:
                sel = min(max(0, len(entries) - 1), sel + avail)
            elif k == curses.KEY_HOME:
                sel = 0
            elif k == curses.KEY_END:
                sel = max(0, len(entries) - 1)
            elif k in ENTER or k == curses.KEY_RIGHT:
                if cur and cur["is_dir"]:
                    self.note("files", "open " + cur["path"])
                    cwd, sel, top, entries = cur["path"], 0, 0, None
                    marks.clear()
                elif cur and cur["name"].lower().endswith(".sh"):
                    self.safe(self.op_run_script, cur)
                elif cur:
                    self.file_info(cur)
            elif k in BACK or k == curses.KEY_LEFT:
                if cwd != "/":
                    old = os.path.basename(cwd)
                    cwd, entries = os.path.dirname(cwd) or "/", None
                    marks.clear()
                    try:
                        names = [e["name"] for e in files.list_dir(cwd)]
                        sel = names.index(old) if old in names else 0
                    except (OSError, ValueError):
                        sel = 0
            elif k == ESC or k == "q":
                return
            elif k == " " and cur:
                marks ^= {cur["path"]}
                sel = min(len(entries) - 1, sel + 1)
            elif k == "u":
                marks.clear()
            elif k in (3, "c") and cur:
                self.clip = ("copy", self.targets(entries, sel, marks))
                self.msg = "Copied %d item(s) to the clipboard" % len(self.clip[1])
            elif k in (24, "x") and cur:
                self.clip = ("cut", self.targets(entries, sel, marks))
                self.msg = "Cut %d item(s): paste into another folder" % len(self.clip[1])
            elif k in (22, "v"):
                if self.safe(self.op_paste, cwd):
                    entries = None
                    marks.clear()
                entries = None
            elif k in (curses.KEY_DC, "d") and cur:
                if self.safe(self.op_delete, self.targets(entries, sel, marks)):
                    marks.clear()
                entries = None
            elif k == "s" and cur:
                for p in self.targets(entries, sel, marks):
                    ui.box("Measuring", [os.path.basename(p)])
                    sizes[p] = files.tree_size(p, max_seconds=15)
            elif k == "S":
                ui.box("Measuring", ["Calculating sizes of every item (up to 15 s each)..."])
                for en in entries:
                    sizes[en["path"]] = files.tree_size(en["path"], max_seconds=15)
                sort, entries = "size", None
            elif k == "o":
                sort = "name" if sort == "size" else "size"
                entries = None
            elif k == "m":
                self.safe(self.op_mkdir, cwd)
                entries = None
            elif k == "i" and cur:
                self.file_info(cur)
            elif k == "r":
                entries = None

    @staticmethod
    def _file_row(name, size, mw):
        """One file row: the name on the left, the size at the right edge of the box."""
        nw = max(10, mw - 12)
        return _trunc(name, nw - 1).ljust(nw) + size.rjust(12)

    @staticmethod
    def targets(entries, sel, marks):
        exist = [p for p in marks if os.path.lexists(p)]
        return exist or [entries[sel]["path"]]

    def file_info(self, en):
        import pwd
        import stat as st
        try:
            owner = pwd.getpwuid(en["uid"]).pw_name
        except KeyError:
            owner = str(en["uid"])
        z, why = files.zone(en["path"])
        lines = [en["path"], "", "Type: " + ("folder" if en["is_dir"] else "link" if en["is_link"] else "file"),
                 "Size: " + C.human(en["size"]), "Mode: %s  Owner: %s" % (st.filemode(en["mode"]), owner),
                 "Modified: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(en["mtime"]))]
        if z:
            lines += ["", "CAUTION: " + why]
        self.ui.alert("Info", lines, "bad" if z == 2 else "warn" if z == 1 else "normal")

    def op_mkdir(self, cwd):
        name = self.ui.ask("New folder", ["Inside: " + cwd], prompt="name: ")
        if not name:
            return
        if "/" in name or name in (".", ".."):
            self.ui.alert("Invalid name", ["A folder name cannot contain /"], "bad")
            return
        if os.geteuid() == 0 and not self.require_admin("Create folder " + name):
            return
        os.mkdir(os.path.join(cwd, name))
        C.log_event("mkdir", path=os.path.join(cwd, name))
        self.note("files", "mkdir " + os.path.join(cwd, name))

    def op_paste(self, cwd):
        ui = self.ui
        if not self.clip:
            self.msg = "Clipboard is empty"
            return False
        kind, paths = self.clip
        paths = [p for p in paths if os.path.lexists(p)]
        if not paths:
            self.clip = None
            return False
        ui.box("Checking", ["Measuring what will be copied..."])
        total = sum(files.tree_size(p, same_dev=False, max_seconds=8)[0] for p in paths)
        dst_dev = os.stat(cwd).st_dev
        needs_space = kind == "copy" or any(os.lstat(p).st_dev != dst_dev for p in paths)
        if needs_space and total > files.fs_free(cwd):
            ui.alert("Not enough space", ["Need about %s but only %s is free in:" % (
                C.human(total), C.human(files.fs_free(cwd))), cwd], "bad")
            return False
        level = files.zone(cwd)[0]
        if kind == "cut":
            level = max([level] + [files.zone(p)[0] for p in paths])
        lines = ["%s %d item(s), about %s, into:" % ("Move" if kind == "cut" else "Copy", len(paths),
                                                    C.human(total)), cwd, ""]
        lines += [" - " + os.path.basename(p) for p in paths[:6]]
        if len(paths) > 6:
            lines.append(" ... and %d more" % (len(paths) - 6))
        if kind == "cut":
            lines += ["", "Across drives: copy, verify, then remove the original.",
                      "Inside one disk: rename only (no space is freed)."]
        if level:
            lines += ["", "CAUTION: source or destination is in a sensitive area."]
        if not ui.confirm("Paste", lines, "bad" if level == 2 else "warn" if level else "normal"):
            return False
        if os.geteuid() == 0 and not self.require_admin("%s files" % ("Move" if kind == "cut" else "Copy")):
            return False
        done, errors = [], []
        for p in paths:
            ui.box("Working", [os.path.basename(p), "", "Please wait; large files take time."])
            try:
                if kind == "cut":
                    dst, how = files.move_item(p, cwd)
                else:
                    dst, how = files.copy_item(p, cwd), "copied"
                done.append("%s: %s" % (os.path.basename(p), how))
                C.log_event("paste", op=kind, src=p, dst=dst)
                self.note("files", "%s %s -> %s" % (kind, p, dst))
            except Exception as e:
                errors.append("%s: %s" % (os.path.basename(p), e))
                C.log_event("paste_error", op=kind, src=p, err=str(e))
        if kind == "cut":
            self.clip = None
        ui.alert("Paste finished", done[:8] + errors[:8] + ["", "Free space here: " + C.human(files.fs_free(cwd))],
                 "bad" if errors else "ok")
        return True

    def op_delete(self, paths):
        ui = self.ui
        ui.box("Checking", ["Measuring what will be deleted..."])
        total, partial, level, why = 0, False, 0, ""
        for p in paths:
            sz, part = files.tree_size(p, max_seconds=6)
            total += sz
            partial = partial or part
            z, w = files.zone(p)
            if z > level:
                level, why = z, w
        lines = ["These will be PERMANENTLY deleted (there is no Trash here):", ""]
        lines += [" - " + p for p in paths[:6]]
        if len(paths) > 6:
            lines.append(" ... and %d more" % (len(paths) - 6))
        lines += ["", "Size: %s%s" % (C.human(total), " or more" if partial else "")]
        if level == 2:
            lines += ["", "WARNING: " + why, "Deleting this can stop your system from booting or logging in."]
            ok = ui.confirm_typed("Delete?", lines, "DELETE")
        else:
            if level == 1:
                lines += ["", "Careful: " + why]
            ok = ui.confirm("Delete?", lines, "warn" if level else "normal", yes="Enter = Delete")
        if not ok:
            return False
        if os.geteuid() == 0 and not self.require_admin("Delete %d item(s)" % len(paths)):
            return False
        before = files.fs_free(os.path.dirname(paths[0]) or "/")
        errors = []
        for p in paths:
            ui.box("Deleting", [p])
            try:
                files.delete_item(p)
                C.log_event("delete", path=p)
                self.note("files", "delete " + p)
            except Exception as e:
                errors.append("%s: %s" % (p, e))
                C.log_event("delete_error", path=p, err=str(e))
        after = files.fs_free(os.path.dirname(paths[0]) or "/")
        ui.alert("Delete finished", errors[:8] + ["Free space now: %s (changed by %s)" % (
            C.human(after), C.human(after - before))], "bad" if errors else "ok")
        return True

    def op_run_script(self, en):
        ui = self.ui
        path = en["path"]
        level, why = files.zone(path)
        lines = [path, "",
                 "This file will be marked executable and then run with /bin/sh.",
                 "Only continue if you trust this script.", "", "First lines of the script:"]
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                head = [l.rstrip()[:70] for _, l in zip(range(8), f)]
        except OSError:
            head = ["(cannot read the file)"]
        lines += ["  " + l for l in head]
        if level:
            lines += ["", "CAUTION: " + why]
        lines += ["", "An admin password is required.", "", "Run it?"]
        if not ui.confirm("Run shell script?", lines, "bad" if level == 2 else "warn" if level else "normal",
                          yes="Enter = Yes", no="Esc = No"):
            self.note("script", "declined " + path)
            return
        got = self.require_admin("Run script " + os.path.basename(path))
        if not got:
            self.note("script", "password cancelled " + path)
            return
        try:
            mode = os.stat(path).st_mode
            os.chmod(path, mode | 0o111)
        except OSError as e:
            ui.alert("Could not mark executable", [str(e), "It will still be started with sh."], "warn")
        self.note("script", "run " + path)
        self.run_pane("Script " + os.path.basename(path), "/bin/sh " + shlex.quote(path),
                      sudo=(os.geteuid() != 0), password=got[1])

    # ------------------------------------------------------------- shell
    def screen_shell(self):
        ui = self.ui
        if not self.cfg.get("advanced_mode"):
            ui.alert("Advanced mode is off", ["Turn it on in Settings first."], "warn")
            return
        self.note("shell", "open requested")
        if not ui.confirm("Advanced shell", [
                "This opens a real shell with FULL ACCESS%s." % (" as root" if os.geteuid() == 0 else ""),
                "Whatever you type is executed. Use F2 to insert saved snippets;",
                "they are only typed, never run until you press Enter.", "",
                "Leave with F10 (or Ctrl+])."], "warn"):
            return
        if not self.require_admin("Open the advanced shell"):
            return
        H, W = ui.scr.getmaxyx()
        sh = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"
        argv = [sh, "--noprofile", "--norc", "--noediting", "-i"] if sh.endswith("bash") else [sh, "-i"]
        run = PtyRun(argv, rows=max(10, H - 3), cols=max(40, ui.avail_width() - 2),
                     env={"TERM": "dumb", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PATH": PATH_ENV,
                          "PS1": "llr# "})
        tb = TermBuffer()
        hold = [0, 0]
        C.log_event("shell_open")
        try:
            while True:
                got = run.read(0.0)
                if got:
                    tb.feed(got)
                if run.eof or run.poll() is not None:
                    ui.alert("Shell closed", ["The shell has exited."])
                    return
                want_w = max([len(l) for l in tb.lines[-200:]] + [0]) + 2
                rows = ui.frame("Advanced shell", [("F2", "Snippets"), ("F10", "Leave shell"),
                                                   ("Ctrl+C", "Interrupt")],
                                cw=want_w, ch=len(tb.lines), hold=hold, minw=60, minh=12)
                for i, l in enumerate(tb.lines[-rows:]):
                    ui.text(i, 1, l)
                k = ui.getkey(timeout=60)
                if k is None or k == curses.KEY_RESIZE:
                    continue
                if k == curses.KEY_F10 or k == 29:
                    if ui.confirm("Leave the shell?", ["Close the shell session?"], "warn"):
                        return
                elif k == curses.KEY_F2:
                    snip = self.pick_snippet()
                    if snip:
                        run.write(snip.encode())
                else:
                    b = key_to_bytes(k)
                    if b:
                        run.write(b)
        finally:
            C.log_event("shell_close")
            run.close()

    def pick_snippet(self):
        ui = self.ui
        profs = profiles.load_all(C.PROFILE_DIR)
        if not profs:
            ui.alert("No profiles", ["No command profiles found in " + C.PROFILE_DIR,
                                     "Create one in the GUI app (Profiles tab)."], "warn")
            return None
        i = ui.menu("Snippet profiles", [("%s%s" % (p["name"], "  (external)" if p["source"] == "external" else ""),
                                         "warn" if p["source"] == "external" else None) for p in profs],
                    detail=lambda k: [profs[k]["description"] or "(no description)"])
        if i is None:
            return None
        p = profs[i]
        if not p["commands"]:
            ui.alert("Empty profile", ["This profile has no commands."])
            return None
        j = ui.menu("Snippets: " + p["name"],
                    [(("!! " if profiles.scan_command(c["cmd"]) else "") + c["title"], None)
                     for c in p["commands"]],
                    detail=lambda k: [p["commands"][k]["cmd"], p["commands"][k]["note"]])
        if j is None:
            return None
        c = p["commands"][j]
        flags = profiles.scan_command(c["cmd"])
        if flags or p["source"] == "external":
            lines = []
            if p["source"] == "external":
                lines.append("This profile came from an external source.")
            if flags:
                lines.append("FLAGGED: " + "; ".join(flags))
            lines += ["", c["cmd"], "", "It will be typed but not run. Insert it?"]
            if not ui.confirm("Check this command", lines, "bad" if flags else "warn"):
                return None
        return c["cmd"]

    # ----------------------------------------------------------- settings
    def screen_settings(self):
        ui = self.ui
        themes = list(C.THEMES) + ["custom"]
        positions = ["bottom", "top", "side"]
        sel = 0
        while True:
            paths = reserve.all_paths(self.cfg)
            total = reserve.total_status(self.cfg)
            header = ["Theme: %s   Hint bar: %s   Font size: %s" % (
                self.cfg["theme"].capitalize(), self.cfg["hint_pos"], self.cfg.get("font_size", "default")),
                "Advanced mode: %s   Log every move: %s" % (
                    "ON" if self.cfg["advanced_mode"] else "off",
                    "ON" if self.cfg.get("log_every_move") else "off"),
                "Total reserve: %s" % (C.human(total) if total else "none"),
                "Reserve file: " + (paths[0] if paths else "(not set)")]
            for p in paths[1:]:
                header.append("              " + p)
            header.append("Backup folder: %s" % (self.cfg["backup_dir"] or "(not set; use the GUI Backup tab)"))
            header.append("Log folder: %s" % (userlog.effective_dir(self.cfg) or "(not set)"))
            items = [("Turn advanced mode on/off (admin password)", None),
                     ("Change theme", None),
                     ("Move the key-hint bar (bottom/top/side)", None),
                     ("Box alignment (start/center/end)", None),
                     ("Change font size", None)]
            snotes = ["Raw keyboard shell. Needs the admin password.",
                      "Cycles through the colour themes.",
                      "Moves the key-hint bar: bottom, top or side.",
                      "Puts every box at the left (start), middle (center) or right (end).",
                      "Cycles the console font size (needs an installed font)."]
            i = ui.menu("Settings", items, header=header, start=sel,
                        detail=lambda k: [snotes[k]])
            if i is None:
                return
            sel = i
            self.note("settings", items[i][0])
            if i == 0:
                if self.require_admin("Change advanced mode"):
                    self.cfg["advanced_mode"] = not self.cfg["advanced_mode"]
                    self.save_config()
            elif i == 1:
                self.cfg["theme"] = themes[(themes.index(self.cfg["theme"]) + 1) % len(themes)] \
                    if self.cfg["theme"] in themes else "classic"
                ui.retheme()
                self.save_config()
            elif i == 2:
                self.cfg["hint_pos"] = positions[(positions.index(self.cfg["hint_pos"]) + 1) % 3]
                self.save_config()
            elif i == 3:
                cur = self.cfg.get("align", "start")
                self.cfg["align"] = C.ALIGNS[(C.ALIGNS.index(cur) + 1) % 3] if cur in C.ALIGNS else "start"
                self.save_config()
            elif i == 4:
                cur = self.cfg.get("font_size", "default")
                self.cfg["font_size"] = C.FONT_SIZES[(C.FONT_SIZES.index(cur) + 1) % len(C.FONT_SIZES)] \
                    if cur in C.FONT_SIZES else "default"
                if not C.apply_font(self.cfg["font_size"]):
                    ui.alert("Font not available", ["No console font of this size is installed",
                                                    "(package: console-setup or kbd/fonts-terminus)."], "warn")
                self.save_config()

    def screen_help(self):
        ui = self.ui
        sel = 0
        while True:
            i = ui.menu("Help", [("How this console works", None), ("About", None)], start=sel,
                        detail=lambda k: [["Keys, screens and safety notes.",
                                           "Screenshot: PrtSc, or F12."],
                                          ["Version, what it does, where files are kept."]][k])
            if i is None:
                return
            sel = i
            if i == 0:
                ui.pager("Help", HELP_LINES)
            else:
                ui.pager("About", about_lines())


def _run(scr):
    app = App(scr)
    return app.home()


def main():
    try:
        C.apply_font(C.load_config().get("font_size", "default"))
    except Exception:
        pass
    os.environ.setdefault("ESCDELAY", "40")
    os.environ.setdefault("TERM", "linux")
    try:
        result = curses.wrapper(_run)
    except KeyboardInterrupt:
        result = None
    if result == "restart":
        os.execv(sys.executable, [sys.executable] + sys.argv)
