"""Desktop front end: customise the recovery console, manage backup, reserve and profiles."""
import json
import os
import subprocess
import sys

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import common as C
from . import profiles, reserve, userlog

OPT = "/opt/llr/bin"
VGA = {"black": "#000000", "red": "#aa0000", "green": "#00aa00", "yellow": "#aa5500",
       "blue": "#0000aa", "magenta": "#aa00aa", "cyan": "#00aaaa", "white": "#aaaaaa"}
VGA_BRIGHT = {"black": "#555555", "red": "#ff5555", "green": "#55ff55", "yellow": "#ffff55",
              "blue": "#5555ff", "magenta": "#ff55ff", "cyan": "#55ffff", "white": "#ffffff"}


def helper(name):
    p = os.path.join(OPT, name)
    return p if os.path.exists(p) else os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", name)


def apply_dark(app, on):
    """Switch the whole settings window between light (system default) and dark."""
    if on:
        app.setStyle("Fusion")
        pal = QPalette()
        bg, base, text = QColor(45, 45, 48), QColor(30, 30, 32), QColor(230, 230, 230)
        pal.setColor(QPalette.Window, bg)
        pal.setColor(QPalette.WindowText, text)
        pal.setColor(QPalette.Base, base)
        pal.setColor(QPalette.AlternateBase, bg)
        pal.setColor(QPalette.ToolTipBase, base)
        pal.setColor(QPalette.ToolTipText, text)
        pal.setColor(QPalette.Text, text)
        pal.setColor(QPalette.Button, bg)
        pal.setColor(QPalette.ButtonText, text)
        pal.setColor(QPalette.BrightText, QColor(255, 80, 80))
        pal.setColor(QPalette.Highlight, QColor(60, 120, 200))
        pal.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
        pal.setColor(QPalette.PlaceholderText, QColor(140, 140, 140))
        for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
            pal.setColor(QPalette.Disabled, role, QColor(120, 120, 120))
        app.setPalette(pal)
        app.setStyleSheet("QPlainTextEdit#logview { background:#1e1f22; color:#b8d8c4; "
                          "font-family: monospace; font-size: 13px; border: 1px solid #44484d; }")
    else:
        app.setPalette(app.style().standardPalette())
        app.setStyleSheet("QPlainTextEdit#logview { background:#f4f7f4; color:#2a4a3c; "
                          "font-family: monospace; font-size: 13px; border: 1px solid #d5e0d8; }")


def priv(args, stdin_text="", script="llr-config-write"):
    """Run a privileged helper through pkexec (or directly when LLR_NO_PKEXEC=1)."""
    argv = [helper(script)] + args
    if not os.environ.get("LLR_NO_PKEXEC"):
        argv = ["pkexec"] + argv
    try:
        r = subprocess.run(argv, input=stdin_text, capture_output=True, text=True, timeout=600)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def spec_colors(spec):
    fgs, bg = spec.split(":")
    fg = fgs.split("+")[0]
    return (VGA_BRIGHT if fgs.endswith("+bold") else VGA)[fg], VGA[bg]


def preview_html(spec, hint_pos, align="start"):
    def line(role, text):
        fg, bg = spec_colors(spec[role])
        t = (text.strip() if align != "start" else text + " " * 44)[:44].replace(" ", "&nbsp;")
        return '<div align="%s" style="color:%s;background:%s">%s</div>' % (
            {"start": "left", "center": "center", "end": "right"}.get(align, "left"), fg, bg, t)

    body = [line("title", " Login Loop Recovery v" + C.VERSION), line("normal", "   Diagnose"),
            line("select", " > Command Book"), line("dir", "   Files/"),
            line("ok", "   [OK] Disk space /"), line("warn", "   [!!] /tmp permissions"),
            line("bad", "   [XX] Display manager"), line("dim", "   (dim helper text)")]
    hints = line("hint", " Up/Down Move  Enter Select  Esc Back")
    html = "".join(body)
    if hint_pos == "top":
        html = hints + html
    elif hint_pos == "bottom":
        html = html + hints
    else:
        html += line("hint", " [Keys shown in a side column on wide screens]")
    cell = {"start": "left", "center": "center", "end": "right"}.get(align, "left")
    return ("<div align='%s' style='background:#000000'>%s</div>" % (cell, html))


class CustomThemeDialog(QDialog):
    """The 10 colour roles (foreground, bold, background = 20 boxes + 10 bold ticks) with a live preview."""

    def __init__(self, parent, base, hint_pos, align):
        super().__init__(parent)
        self.setWindowTitle("Custom theme")
        self.hint_pos, self.align = hint_pos, align
        v = QVBoxLayout(self)
        grid = QGridLayout()
        self.boxes = {}
        grid.addWidget(QLabel("Custom colours (8-colour Linux console; 'bold' = bright)"), 0, 0, 1, 4)
        for col, head in enumerate(("Part", "Text", "", "Background")):
            if head:
                grid.addWidget(QLabel("<b>%s</b>" % head), 1, col)
        for i, role in enumerate(C.THEME_ROLES, 2):
            fgs, bg = base[role].split(":")
            fg = QComboBox()
            fg.addItems(C.COLOR_NAMES)
            fg.setCurrentText(fgs.split("+")[0])
            bold = QCheckBox("bold")
            bold.setChecked(fgs.endswith("+bold"))
            bgc = QComboBox()
            bgc.addItems(C.COLOR_NAMES)
            bgc.setCurrentText(bg)
            self.boxes[role] = (fg, bold, bgc)
            grid.addWidget(QLabel(role), i, 0)
            grid.addWidget(fg, i, 1)
            grid.addWidget(bold, i, 2)
            grid.addWidget(bgc, i, 3)
            for w in (fg, bgc):
                w.currentTextChanged.connect(self.refresh)
            bold.toggled.connect(self.refresh)
        v.addLayout(grid)
        v.addWidget(QLabel("Preview"))
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.RichText)
        self.preview.setStyleSheet("font-family: monospace;")
        v.addWidget(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.refresh()

    def spec(self):
        return {r: "%s%s:%s" % (f.currentText(), "+bold" if b.isChecked() else "", g.currentText())
                for r, (f, b, g) in self.boxes.items()}

    def refresh(self, *_):
        self.preview.setText(preview_html(self.spec(), self.hint_pos, self.align))


class Appearance(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        v = QVBoxLayout(self)
        form = QFormLayout()
        saved_custom = cfg.get("custom_theme") or {}
        self.custom_spec = C.effective_theme({"theme": "custom", "custom_theme": saved_custom}) if saved_custom else {}

        self.theme = QComboBox()
        self.theme.addItems(list(C.THEMES) + ["custom"])
        self.theme.setCurrentText(cfg["theme"])
        self.theme.setFixedWidth(200)
        self.custom_btn = QPushButton("Custom theme")
        self.custom_btn.clicked.connect(self.open_custom)
        theme_row = QHBoxLayout()
        theme_row.addWidget(self.theme)
        theme_row.addWidget(self.custom_btn)
        theme_row.addStretch(1)

        self.hint = QComboBox()
        self.hint.addItems(["bottom", "top", "side"])
        self.hint.setCurrentText(cfg["hint_pos"])
        self.hint.setFixedWidth(200)

        self.align_group = QButtonGroup(self)
        self.align_group.setExclusive(True)
        self.align_btns = {}
        align_row = QHBoxLayout()
        for key, label in (("start", "Align start"), ("center", "Align center"), ("end", "Align end")):
            b = QPushButton(label)
            b.setCheckable(True)
            self.align_group.addButton(b)
            self.align_btns[key] = b
            align_row.addWidget(b)
        align_row.addStretch(1)
        cur_align = cfg.get("align", "start")
        self.align_btns[cur_align if cur_align in self.align_btns else "start"].setChecked(True)

        self.font = QComboBox()
        for size in C.FONT_SIZES:
            self.font.addItem("Default" if size == "default" else "%s px" % size, size)
        i = self.font.findData(cfg.get("font_size", "default"))
        self.font.setCurrentIndex(i if i >= 0 else 0)
        self.font.setFixedWidth(200)
        font_row = QHBoxLayout()
        font_row.addWidget(self.font)
        font_note = QLabel("Needs a matching console font installed (e.g. Terminus).")
        font_note.setStyleSheet("color: gray;")
        font_row.addWidget(font_note)
        font_row.addStretch(1)

        self.adv = QCheckBox("Advanced mode (raw keyboard shell, profile snippets)")
        self.adv.setChecked(cfg["advanced_mode"])
        self.auth = QCheckBox("Ask for the admin password before opening Files")
        self.auth.setChecked(cfg["require_auth_for_files"])
        self.dark = QCheckBox("Dark mode")
        self.dark.setChecked(bool(cfg.get("dark_mode")))
        self.dark.toggled.connect(lambda on: apply_dark(QApplication.instance(), on))
        form.addRow("Theme", theme_row)
        form.addRow("Key-hint bar", self.hint)
        form.addRow("Text align", align_row)
        form.addRow("Font size", font_row)
        form.addRow(self.dark)
        form.addRow(self.adv)
        form.addRow(self.auth)
        v.addLayout(form)
        save = QPushButton("Save appearance and options")
        save.clicked.connect(self.save)
        v.addWidget(save)
        v.addStretch()

    def current_align(self):
        for key, b in self.align_btns.items():
            if b.isChecked():
                return key
        return "start"

    def dialog_base(self):
        if self.custom_spec:
            return dict(self.custom_spec)
        name = self.theme.currentText()
        if name == "custom":
            return C.effective_theme({"theme": "custom", "custom_theme": self.cfg.get("custom_theme")})
        return C.effective_theme({"theme": name})

    def open_custom(self):
        dlg = CustomThemeDialog(self, self.dialog_base(), self.hint.currentText(), self.current_align())
        if dlg.exec() == QDialog.Accepted:
            self.custom_spec = dlg.spec()
            self.theme.setCurrentText("custom")

    def custom_theme(self):
        if self.custom_spec:
            return self.custom_spec
        return self.dialog_base() if self.theme.currentText() == "custom" else {}

    def save(self):
        d = {"theme": self.theme.currentText(), "hint_pos": self.hint.currentText(),
             "align": self.current_align(), "font_size": self.font.currentData(),
             "dark_mode": self.dark.isChecked(), "advanced_mode": self.adv.isChecked(), "require_auth_for_files": self.auth.isChecked(),
             "custom_theme": self.custom_theme()}
        rc, out = priv(["config"], json.dumps(d))
        QMessageBox.information(self, "Appearance", out if out else ("saved" if rc == 0 else "failed"))


class ReserveTab(QWidget):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        form = QFormLayout(self)
        self.path = QLineEdit(cfg["reserve_path"])
        self.mb = QLineEdit(str(max(int(cfg["reserve_mb"]), C.MIN_RESERVE_MB)))
        self.has_home = os.path.ismount("/home")
        self.hpath = QLineEdit(cfg.get("reserve_home_path", C.DEFAULT_HOME_RESERVE_PATH) if self.has_home else "")
        self.hpath.setEnabled(self.has_home)
        if not self.has_home:
            self.hpath.setPlaceholderText("(this PC has no separate home partition)")
        self.status = QLabel()
        form.addRow(QLabel("A reserved block of disk space the recovery tool uses for its own logs and can\n"
                           "release when the disk is full, so you can log in. The file name must end with .llr-reserve.\n"
                           "If /home is a separate partition, it gets its own reserve file of the same size."))
        form.addRow("File (root partition)", self.path)
        form.addRow("File (home partition)", self.hpath)
        form.addRow("Maximum reserve (MB)", self.mb)
        form.addRow(QLabel("Type any number, e.g. 200, 1000 or 1200. Minimum is %d MB (smaller values are raised).\n"
                           "If the disk has less free space, 10%% of the free space is kept free and the rest is reserved."
                           % C.MIN_RESERVE_MB))
        form.addRow("Now", self.status)
        b = QPushButton("Apply (create / resize)")
        b.clicked.connect(self.apply)
        form.addRow(b)
        self.update_status()

    def update_status(self):
        c = dict(self.cfg, reserve_path=self.path.text(),
                 reserve_home_path=self.hpath.text() if self.has_home else "")
        self.status.setText("Wanted %s MB each.\n" % self.cfg.get("reserve_mb", 0) + "\n".join(reserve.describe(c)))

    def apply(self):
        txt = self.mb.text().strip().lower().replace("mb", "").strip()
        if not txt.isdigit():
            QMessageBox.warning(self, "Reserve", "Please type a whole number of MB, like 500.")
            return
        mb = max(int(txt), C.MIN_RESERVE_MB)
        self.mb.setText(str(mb))
        newcfg = {"reserve_path": self.path.text(), "reserve_mb": mb}
        if self.has_home:
            newcfg["reserve_home_path"] = self.hpath.text()
        rc, out = priv(["config"], json.dumps(newcfg))
        if rc == 0:
            self.cfg["reserve_mb"] = mb
            self.cfg["reserve_path"] = self.path.text()
            if self.has_home:
                self.cfg["reserve_home_path"] = self.hpath.text()
            rc, out = priv(["reserve"])
        self.update_status()
        QMessageBox.information(self, "Reserve", out or ("done" if rc == 0 else "failed"))


class BackupTab(QWidget):
    def __init__(self, cfg):
        super().__init__()
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.dir = QLineEdit(cfg["backup_dir"])
        pick = QPushButton("Choose folder...")
        pick.clicked.connect(self.pick)
        row.addWidget(self.dir)
        row.addWidget(pick)
        v.addWidget(QLabel("Folder for the offline copy of the display manager packages.\n"
                           "Best on a separate partition or external drive."))
        v.addLayout(row)
        self.pkgs = QLineEdit()
        self.pkgs.setPlaceholderText("package names, comma separated (empty = detect automatically)")
        v.addWidget(self.pkgs)
        r2 = QHBoxLayout()
        b1, b2 = QPushButton("Download and save packages"), QPushButton("Verify saved packages")
        b1.clicked.connect(self.backup)
        b2.clicked.connect(self.verify)
        r2.addWidget(b1)
        r2.addWidget(b2)
        v.addLayout(r2)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        v.addWidget(self.log)

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, "Backup folder", self.dir.text() or "/")
        if d:
            self.dir.setText(d)

    def run(self, args):
        argv = [helper("llr-backup")] + args
        need_root = "--verify" not in args or not os.access(C.MANIFEST_PATH, os.R_OK)
        if not os.environ.get("LLR_NO_PKEXEC") and need_root and (os.geteuid() != 0):
            argv = ["pkexec"] + argv
        self.log.appendPlainText("$ " + " ".join(argv))
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(
            lambda: self.log.appendPlainText(bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace").rstrip()))
        self.proc.start(argv[0], argv[1:])

    def backup(self):
        if not self.dir.text():
            QMessageBox.warning(self, "Backup", "Choose a folder first.")
            return
        args = ["--dir", self.dir.text()]
        if self.pkgs.text().strip():
            args += ["--pkgs", self.pkgs.text().strip()]
        self.run(args)

    def verify(self):
        self.run(["--verify"])


class LogTab(QWidget):
    """Choose where logs go, see the newest log, and turn activity logging on or off."""

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.real = (cfg.get("log_dir") or cfg.get("backup_dir") or "")
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "Logs are written here. The default is the Offline backup folder.\n"
            "If that drive is not connected, the directory box says it is not available and the log box stays empty.\n"
            "\"Log every move\" records each TUI menu choice, command and file action. "
            "It does not ask for a password. Logging only writes a file.\n"
            "Screenshots (PrtSc or F12 in the recovery console) are saved as HTML pages in the "
            "\"screenshot\" folder inside this folder."))
        row = QHBoxLayout()
        self.dir = QLineEdit()
        self.dir.setReadOnly(True)
        pick = QPushButton("Choose folder...")
        pick.clicked.connect(self.pick)
        row.addWidget(self.dir)
        row.addWidget(pick)
        v.addLayout(row)
        self.configured = QLabel()
        v.addWidget(self.configured)
        self.every = QCheckBox("Log every move")
        self.every.setChecked(bool(cfg.get("log_every_move")))
        v.addWidget(self.every)
        v.addWidget(QLabel("Last log"))
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setObjectName("logview")
        v.addWidget(self.view)
        buttons = QHBoxLayout()
        save = QPushButton("Save log settings")
        save.clicked.connect(self.save)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_view)
        buttons.addWidget(save)
        buttons.addWidget(refresh)
        v.addLayout(buttons)
        self.refresh_view()

    def pick(self):
        start = self.real if self.real and os.path.isdir(self.real) else "/"
        chosen = QFileDialog.getExistingDirectory(self, "Log folder", start)
        if chosen:
            self.real = chosen
            self.refresh_view()

    def refresh_view(self):
        probe = {"log_dir": self.real, "backup_dir": "", "log_every_move": False}
        _path, err = userlog.availability(probe)
        if err or not self.real:
            self.dir.setText(userlog.GUI_UNAVAILABLE)
            self.dir.setStyleSheet("color:#8a3b3b; background:#f8f1f1;")
            self.view.clear()
            shown = self.real or "(not set - default is the Offline backup folder)"
            self.configured.setText("Configured path: %s" % shown)
            return
        self.dir.setText(self.real)
        self.dir.setStyleSheet("")
        self.configured.setText("Logging to this folder.")
        self.view.setPlainText(userlog.latest_text(probe))

    def save(self):
        payload = {"log_every_move": self.every.isChecked()}
        if self.real and os.path.isabs(self.real):
            payload["log_dir"] = self.real
        elif not (self.cfg.get("log_dir") or self.cfg.get("backup_dir")):
            QMessageBox.warning(self, "Log", "Choose a folder first. The default is the Offline backup folder.")
            return
        rc, out = priv(["config"], json.dumps(payload))
        if rc == 0:
            self.cfg["log_every_move"] = self.every.isChecked()
            if "log_dir" in payload:
                self.cfg["log_dir"] = self.real
        QMessageBox.information(self, "Log", out or ("saved" if rc == 0 else "failed"))
        self.refresh_view()


class ProfilesTab(QWidget):
    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.show_profile)
        left.addWidget(self.list)
        for text, fn in (("New", self.new), ("Delete", self.delete), ("Import...", self.import_), ("Export...", self.export)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            left.addWidget(b)
        h.addLayout(left, 1)
        right = QVBoxLayout()
        form = QFormLayout()
        self.name, self.desc = QLineEdit(), QLineEdit()
        form.addRow("Name", self.name)
        form.addRow("Description", self.desc)
        right.addLayout(form)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Title", "Command (one line)", "Note"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 160)
        self.table.setColumnWidth(1, 320)
        right.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in (("Add command", self.add_row), ("Remove command", self.del_row), ("Save profile", self.save)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        right.addLayout(row)
        right.addWidget(QLabel("Profile commands are only typed into the recovery shell; they never run by themselves."))
        h.addLayout(right, 3)
        self.profs = []
        self.reload()

    def reload(self):
        self.profs = profiles.load_all(C.PROFILE_DIR)
        self.list.clear()
        for p in self.profs:
            self.list.addItem(p["name"] + ("  (external)" if p["source"] == "external" else ""))

    def show_profile(self, i):
        if i < 0 or i >= len(self.profs):
            return
        p = self.profs[i]
        self.name.setText(p["name"])
        self.desc.setText(p["description"])
        self.table.setRowCount(0)
        for c in p["commands"]:
            self.add_row(c["title"], c["cmd"], c["note"])

    def add_row(self, title="", cmd="", note=""):
        if not isinstance(title, str):
            title = cmd = note = ""
        r = self.table.rowCount()
        self.table.insertRow(r)
        for col, val in enumerate((title, cmd, note)):
            self.table.setItem(r, col, QTableWidgetItem(val))

    def del_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def new(self):
        self.name.clear()
        self.desc.clear()
        self.table.setRowCount(0)

    def collect(self, source="local"):
        cmds = []
        for r in range(self.table.rowCount()):
            g = lambda c: (self.table.item(r, c).text() if self.table.item(r, c) else "")
            if g(1).strip():
                cmds.append({"title": g(0), "cmd": g(1), "note": g(2)})
        return {"name": self.name.text().strip(), "owner": os.environ.get("USER", ""),
                "description": self.desc.text(), "commands": cmds, "source": source}

    def save(self):
        try:
            prof = profiles.validate(self.collect())
        except ValueError as e:
            QMessageBox.warning(self, "Profile", str(e))
            return
        rc, out = priv(["profile"], json.dumps(prof))
        QMessageBox.information(self, "Profile", out or ("saved" if rc == 0 else "failed"))
        self.reload()

    def delete(self):
        i = self.list.currentRow()
        if i < 0:
            return
        if QMessageBox.question(self, "Delete", "Delete profile %s?" % self.profs[i]["name"]) == QMessageBox.Yes:
            rc, out = priv(["delete-profile", self.profs[i]["name"]])
            QMessageBox.information(self, "Profile", out)
            self.reload()

    def export(self):
        try:
            prof = profiles.validate(self.collect())
        except ValueError as e:
            QMessageBox.warning(self, "Profile", str(e))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", prof["name"] + ".json", "JSON (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(prof, f, indent=2, ensure_ascii=False)

    def import_(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                prof = profiles.validate(json.load(f), source="external")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Import", "Not a valid profile: %s" % e)
            return
        lines, flagged = [], 0
        for c in prof["commands"]:
            f = profiles.scan_command(c["cmd"])
            flagged += bool(f)
            lines.append(("!! DANGEROUS (%s)  " % "; ".join(f) if f else "") + c["cmd"])
        msg = "Profile '%s' from an EXTERNAL source has %d command(s)%s.\n\n%s\n\nImporting needs the admin password. " \
              "Commands are never run automatically, but read them carefully.\n\nImport it?" % (
                  prof["name"], len(lines), " (%d flagged)" % flagged if flagged else "", "\n".join(lines[:40]))
        if QMessageBox.question(self, "Import external profile", msg) != QMessageBox.Yes:
            return
        rc, out = priv(["profile-external"], json.dumps(prof))
        QMessageBox.information(self, "Import", out or ("saved" if rc == 0 else "failed"))
        self.reload()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("llr-gui")
    app.setApplicationDisplayName("Login Loop Recovery")
    app.setDesktopFileName("llr-gui")
    cfg = C.load_config()
    apply_dark(app, bool(cfg.get("dark_mode")))
    tabs = QTabWidget()
    tabs.setWindowTitle("Login Loop Recovery v%s - settings" % C.VERSION)
    tabs.addTab(Appearance(cfg), "Appearance")
    tabs.addTab(ReserveTab(cfg), "Reserve space")
    tabs.addTab(BackupTab(cfg), "Offline backup")
    tabs.addTab(LogTab(cfg), "Log && Screenshot")
    tabs.addTab(ProfilesTab(), "Command profiles")
    tabs.resize(900, 640)
    tabs.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
