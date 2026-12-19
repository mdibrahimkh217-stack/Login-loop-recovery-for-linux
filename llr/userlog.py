"""User-facing logs in the folder chosen in the GUI (default: the offline backup folder).

The recovery console already runs as root, so writing these files does not ask for a
password. The internal tool log in /var/log/llr is separate and stays where it is.
"""
import os
import time

UNAVAILABLE = "Logging directory is not available"
GUI_UNAVAILABLE = "log directory is not available"


def effective_dir(cfg):
    """Explicit log folder, otherwise the offline backup folder."""
    chosen = (cfg.get("log_dir") or "").strip()
    if chosen:
        return chosen
    return (cfg.get("backup_dir") or "").strip()


def _same_device(a, b):
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return False


def _external_unplugged(path):
    """True when a /media or /run/media path is only an empty mount folder on the root disk.

    Desktop automount points stay as directories after the drive is removed. If that
    folder is on the same filesystem as /, the external drive is not connected.
    """
    norm = os.path.abspath(path)
    if not (norm.startswith("/media/") or norm.startswith("/run/media/")):
        return False
    if not os.path.isdir(path):
        return True
    return _same_device(path, "/")


def availability(cfg):
    """Return (directory, None) or (None, UNAVAILABLE)."""
    path = effective_dir(cfg)
    if not path or not os.path.isdir(path) or _external_unplugged(path):
        return None, UNAVAILABLE
    if not os.access(path, os.R_OK | os.W_OK):
        return None, UNAVAILABLE
    return path, None


def _write(directory, name, text, append):
    if not os.path.isdir(directory) or _external_unplugged(directory):
        raise OSError(UNAVAILABLE)
    path = os.path.join(directory, name)
    with open(path, "a" if append else "w", encoding="utf-8") as f:
        f.write(text)
        if text and not text.endswith("\n"):
            f.write("\n")
    return path


def save_diagnose(cfg, checks, env=None):
    """Write one dated diagnose report. Does nothing destructive."""
    directory, err = availability(cfg)
    if err:
        return False, err
    stamp = time.strftime("%Y%m%d-%H%M%S")
    lines = ["Login Loop Recovery - diagnose", time.strftime("%Y-%m-%d %H:%M:%S")]
    if env:
        lines.append("%s | packages: %s | display: %s" % (
            env.get("pretty", ""), env.get("pm", ""), env.get("dm", "")))
    lines.append("")
    for c in checks:
        lines.append("[%s] %s" % (c.status.upper(), c.name))
        lines.append("  " + (c.detail or ""))
        lines.append("")
    try:
        path = _write(directory, "llr-diagnose-%s.log" % stamp, "\n".join(lines), False)
    except OSError as e:
        return False, str(e)
    return True, path


def append_move(cfg, action, detail=""):
    """Append one activity line, only when "Log every move" is on. Never asks for a password."""
    if not cfg.get("log_every_move"):
        return False
    directory, err = availability(cfg)
    if err:
        return False
    line = "%s  [%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), action, detail)
    try:
        _write(directory, "llr-moves-%s.log" % time.strftime("%Y%m%d"), line, True)
    except OSError:
        return False
    return True


def list_logs(directory):
    found = []
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    for name in names:
        if not (name.startswith("llr-") and name.endswith(".log")):
            continue
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            found.append((mtime, path))
    found.sort(key=lambda item: item[0], reverse=True)
    return found


def read_log(path, limit=4000):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    if len(lines) > limit:
        return ["... older lines omitted ..."] + lines[-limit:]
    return lines or ["(empty log)"]


def latest_text(cfg):
    """Text of the newest log file, for the GUI log box. Empty when the folder is gone."""
    directory, err = availability(cfg)
    if err:
        return ""
    found = list_logs(directory)
    if not found:
        return "(no log files yet)"
    _mtime, path = found[0]
    try:
        lines = read_log(path, limit=200)
    except OSError:
        return ""
    return "File: %s\n\n%s" % (os.path.basename(path), "\n".join(lines))


SHOT_FOLDER = "screenshot"


def shot_dir(directory):
    return os.path.join(directory, SHOT_FOLDER)


def save_screenshot(cfg, html):
    """Write one HTML screenshot named by date and time into <log folder>/screenshot."""
    directory, err = availability(cfg)
    if err:
        return False, err
    folder = shot_dir(directory)
    try:
        os.makedirs(folder, exist_ok=True)
        base = time.strftime("%Y-%m-%d_%H-%M-%S")
        path, n = os.path.join(folder, base + ".html"), 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(folder, "%s_%d.html" % (base, n))
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
    except OSError as e:
        return False, str(e)
    return True, path


def list_shots(directory):
    folder = shot_dir(directory)
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        path = os.path.join(folder, name)
        if name.endswith(".html") and os.path.isfile(path):
            try:
                found.append((os.path.getmtime(path), path))
            except OSError:
                continue
    found.sort(key=lambda item: item[0], reverse=True)
    return found
