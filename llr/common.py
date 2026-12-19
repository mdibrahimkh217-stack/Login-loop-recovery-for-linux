"""Shared helpers for Login Loop Recovery."""
import errno
import grp
import json
import os
import pwd
import re
import subprocess
import time

VERSION = "0.3.11"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(APP_DIR, "data")
CONF_DIR = os.environ.get("LLR_CONF_DIR", "/etc/llr")
LOG_DIR = os.environ.get("LLR_LOG_DIR", "/var/log/llr")
CONFIG_PATH = os.path.join(CONF_DIR, "config.json")
PROFILE_DIR = os.path.join(CONF_DIR, "profiles")
MANIFEST_PATH = os.path.join(CONF_DIR, "manifest.sha256")
MiB = 1024 * 1024

DEFAULT_RESERVE_PATH = "/var/lib/llr/space.llr-reserve"
DEFAULT_HOME_RESERVE_PATH = "/home/.llr/space.llr-reserve"  # used only if /home is a separate mount
MIN_RESERVE_MB = 100
FREE_KEEP_RATIO = 0.10  # when free space is short, keep 10% of it free

DEFAULT_CONFIG = {
    "theme": "classic",
    "custom_theme": {},
    "hint_pos": "bottom",
    "align": "start",
    "font_size": "default",
    "dark_mode": False,
    "advanced_mode": False,
    "require_auth_for_files": True,
    "reserve_mb": 500,
    "reserve_path": DEFAULT_RESERVE_PATH,
    "reserve_home_path": DEFAULT_HOME_RESERVE_PATH,
    "backup_dir": "",
    "log_dir": "",
    "log_every_move": False,
}

ALIGNS = ["start", "center", "end"]
FONT_SIZES = ["default", "12", "14", "16", "18", "20", "24", "28", "32"]  # console font height in pixels

COLOR_NAMES = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
THEME_ROLES = ["normal", "select", "title", "hint", "key", "ok", "warn", "bad", "dim", "dir"]
SPEC_RE = re.compile(
    r"^(black|red|green|yellow|blue|magenta|cyan|white)(\+bold)?:"
    r"(black|red|green|yellow|blue|magenta|cyan|white)$"
)

# "fg[+bold]:bg" -- the Linux console has 8 colors, bold gives bright foregrounds
THEMES = {
    "classic": dict(normal="white:blue", select="black:cyan", title="yellow+bold:blue",
                    hint="black:white", key="red:white", ok="green+bold:blue",
                    warn="yellow+bold:blue", bad="white+bold:red", dim="cyan:blue",
                    dir="white+bold:blue"),
    "dark": dict(normal="white:black", select="black:white", title="cyan+bold:black",
                 hint="black:cyan", key="red:cyan", ok="green+bold:black",
                 warn="yellow+bold:black", bad="white+bold:red", dim="blue+bold:black",
                 dir="cyan+bold:black"),
    "light": dict(normal="black:white", select="white+bold:blue", title="blue:white",
                  hint="white+bold:blue", key="yellow+bold:blue", ok="green:white",
                  warn="red:white", bad="white+bold:red", dim="blue:white",
                  dir="blue+bold:white"),
    "green": dict(normal="green:black", select="black:green", title="green+bold:black",
                  hint="black:green", key="white+bold:green", ok="green+bold:black",
                  warn="yellow+bold:black", bad="red+bold:black", dim="green:black",
                  dir="green+bold:black"),
    "amber": dict(normal="yellow:black", select="black:yellow", title="yellow+bold:black",
                  hint="black:yellow", key="red:yellow", ok="green+bold:black",
                  warn="white+bold:black", bad="red+bold:black", dim="yellow:black",
                  dir="yellow+bold:black"),
    "ocean": dict(normal="cyan:black", select="black:cyan", title="white+bold:blue",
                  hint="white+bold:blue", key="yellow+bold:blue", ok="green+bold:black",
                  warn="yellow+bold:black", bad="red+bold:black", dim="blue+bold:black",
                  dir="cyan+bold:black"),
    "violet": dict(normal="magenta+bold:black", select="black:magenta", title="white+bold:magenta",
                   hint="black:magenta", key="white+bold:magenta", ok="green+bold:black",
                   warn="yellow+bold:black", bad="red+bold:black", dim="magenta:black",
                   dir="magenta+bold:black"),
    "royal": dict(normal="white:magenta", select="black:white", title="yellow+bold:magenta",
                  hint="black:white", key="magenta:white", ok="green+bold:magenta",
                  warn="yellow+bold:magenta", bad="white+bold:red", dim="white:magenta",
                  dir="white+bold:magenta"),
    "ember": dict(normal="white:black", select="white+bold:red", title="yellow+bold:red",
                  hint="white+bold:red", key="yellow+bold:red", ok="green+bold:black",
                  warn="yellow+bold:black", bad="red+bold:black", dim="red:black",
                  dir="red+bold:black"),
    "contrast": dict(normal="white+bold:black", select="black:yellow", title="black:white",
                     hint="black:white", key="red:white", ok="green+bold:black",
                     warn="yellow+bold:black", bad="white+bold:red", dim="white:black",
                     dir="yellow+bold:black"),
    "aqua": dict(normal="black:cyan", select="white+bold:blue", title="blue:cyan",
                 hint="white+bold:blue", key="yellow+bold:blue", ok="white+bold:green",
                 warn="black:yellow", bad="white+bold:red", dim="blue:cyan",
                 dir="blue+bold:cyan"),
    "paper": dict(normal="black:white", select="black:yellow", title="red:white",
                  hint="black:yellow", key="red:yellow", ok="green:white",
                  warn="magenta:white", bad="white+bold:red", dim="blue:white",
                  dir="blue+bold:white"),
    "mono": dict(normal="white:black", select="black:white", title="black:white",
                 hint="black:white", key="white+bold:black", ok="white+bold:black",
                 warn="white+bold:black", bad="black:white", dim="white:black",
                 dir="white+bold:black"),
    "neon": dict(normal="white:black", select="black:magenta", title="cyan+bold:black",
                 hint="black:cyan", key="red:cyan", ok="green+bold:black",
                 warn="yellow+bold:black", bad="magenta+bold:black", dim="cyan:black",
                 dir="magenta+bold:black"),
}


def effective_theme(cfg):
    """Return a complete role->spec mapping for the configured theme."""
    base = dict(THEMES["classic"])
    name = cfg.get("theme", "classic")
    if name == "custom":
        for role, spec in (cfg.get("custom_theme") or {}).items():
            if role in base and isinstance(spec, str) and SPEC_RE.match(spec):
                base[role] = spec
    elif name in THEMES:
        base.update(THEMES[name])
    return base


_FONT_DIRS = ("/usr/share/consolefonts", "/usr/share/kbd/consolefonts", "/lib/kbd/consolefonts")
_FONT_PREFIXES = ("Lat15-Terminus%s", "Uni3-Terminus%s", "Lat2-Terminus%s", "ter-v%sn", "ter-%sn",
                  "Lat15-TerminusBold%s", "Lat15-Fixed%s", "Lat2-Fixed%s")


def find_console_font(size):
    """Return the path of an installed console font of this pixel height, or ''."""
    import glob
    for pre in _FONT_PREFIXES:
        for d in _FONT_DIRS:
            for hit in sorted(glob.glob(os.path.join(d, (pre % size) + ".*"))):
                if hit.endswith((".psf", ".psf.gz", ".psfu", ".psfu.gz", ".fnt", ".fnt.gz")):
                    return hit
    return ""


def apply_font(size, tty=None):
    """Change the text console font (root only, best effort). 'default' restores the default font."""
    import shutil
    exe = shutil.which("setfont")
    if not exe or os.geteuid() != 0:
        return False
    if tty is None:
        try:
            tty = os.ttyname(0)
        except OSError:
            tty = "/dev/tty0"
    args = [exe, "-C", tty]
    if size != "default":
        path = find_console_font(size)
        if not path:
            return False
        args.append(path)
    rc, _ = run(args, timeout=10)
    return rc == 0


def human(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return ("%.0f %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def load_config(path=None):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(path or CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k, v in data.items():
                if k in DEFAULT_CONFIG:
                    cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def write_json_atomic(path, obj, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def log_event(kind, /, **fields):
    """Append one JSON line to the log. If the disk is full, free 1 MiB of
    the reserve file once and retry."""
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind}
    rec.update(fields)
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    for attempt in (0, 1):
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(os.path.join(LOG_DIR, "llr.log"), "a", encoding="utf-8") as f:
                f.write(line)
            return True
        except OSError as e:
            if attempt == 0 and e.errno == errno.ENOSPC:
                try:
                    from . import reserve
                    cfg = load_config()
                    for rp in reserve.all_paths(cfg):
                        try:
                            reserve.shrink(rp, 1 * MiB)
                            break
                        except OSError:
                            continue
                except Exception:
                    pass
                continue
            return False
    return False


def tail_log(n=15):
    try:
        with open(os.path.join(LOG_DIR, "llr.log"), encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []


# ---------------------------------------------------------------- environment

DM_NAMES = {"lightdm": "lightdm", "gdm3": "gdm", "gdm": "gdm", "sddm": "sddm",
            "lxdm": "lxdm", "slim": "slim", "xdm": "xdm"}


def read_os_release():
    out = {}
    for p in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    if "=" in line and not line.startswith("#"):
                        k, v = line.rstrip("\n").split("=", 1)
                        out[k] = v.strip('"')
            break
        except OSError:
            continue
    return out


def detect_pm():
    import shutil
    for exe, name in (("apt-get", "apt"), ("dnf", "dnf"), ("pacman", "pacman"),
                      ("zypper", "zypper")):
        if shutil.which(exe):
            return name
    return "unknown"


def detect_dm():
    """Return (normalized display manager name, systemd unit)."""
    link = "/etc/systemd/system/display-manager.service"
    name = ""
    if os.path.islink(link):
        name = os.path.basename(os.path.realpath(link)).replace(".service", "")
    if not name:
        try:
            with open("/etc/X11/default-display-manager", encoding="utf-8") as f:
                name = os.path.basename(f.read().strip())
        except OSError:
            pass
    if not name:
        for cand in DM_NAMES:
            for d in ("/lib/systemd/system", "/usr/lib/systemd/system", "/etc/systemd/system"):
                if os.path.exists(os.path.join(d, cand + ".service")):
                    name = cand
                    break
            if name:
                break
    norm = DM_NAMES.get(name, name or "unknown")
    unit = "display-manager.service" if os.path.islink(link) else (
        (name + ".service") if name else "display-manager.service")
    return norm, unit


def detect_env():
    osr = read_os_release()
    dm, unit = detect_dm()
    return {"distro": osr.get("ID", "unknown"), "pretty": osr.get("PRETTY_NAME", "Linux"),
            "like": osr.get("ID_LIKE", ""), "pm": detect_pm(), "dm": dm, "dm_unit": unit,
            "root": os.geteuid() == 0}


_HU = [0.0, []]


def human_users():
    now = time.time()
    if now - _HU[0] < 5 and _HU[1]:
        return _HU[1]
    out = []
    for p in pwd.getpwall():
        if 1000 <= p.pw_uid < 60000 and not p.pw_shell.endswith(("nologin", "false")) \
                and os.path.isdir(p.pw_dir):
            out.append(p)
    _HU[0], _HU[1] = now, out
    return out


def admin_users():
    names = set()
    humans = human_users()
    for g in ("sudo", "wheel", "admin"):
        try:
            gr = grp.getgrnam(g)
        except KeyError:
            continue
        names.update(gr.gr_mem)
        names.update(p.pw_name for p in humans if p.pw_gid == gr.gr_gid)
    hn = {p.pw_name for p in humans}
    return sorted(n for n in names if n in hn)


def run(args, timeout=10):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:  # missing binary, timeout...
        return 127, str(e)
