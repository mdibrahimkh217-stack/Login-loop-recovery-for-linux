"""Command profiles: named lists of command snippets (never run automatically)."""
import json
import os
import re
import shlex

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,48}$")
MAX_COMMANDS = 200

DANGEROUS_PATHS = {
    "/", "/*", "~", "~/", "~/*", "$HOME", "$HOME/", "$HOME/*", "/home", "/home/*", "/etc",
    "/etc/*", "/usr", "/usr/*", "/boot", "/boot/*", "/var", "/var/*", "/bin", "/sbin",
    "/lib", "/lib64", "/root", "/root/*",
}

_WHOLE = [
    (re.compile(r"\bdd\b[^;|&]*\bof=/dev/"), "writes raw data to a device (dd)"),
    (re.compile(r"\bmkfs(\.\w+)?\b"), "formats a filesystem"),
    (re.compile(r">\s*/dev/(sd|nvme|vd|hd|mmcblk)"), "overwrites a disk device"),
    (re.compile(r":\(\)\s*\{"), "looks like a fork bomb"),
    (re.compile(r"\bchmod\b[^;|&]*-\w*R\w*[^;|&]*\b(777|a\+rwx)\b"), "recursive chmod 777"),
    (re.compile(r"\bchown\b[^;|&]*-\w*R\w*[^;|&]*\s(/|/home|/etc|/usr|/var)(\s|$)"),
     "recursive chown on a system path"),
    (re.compile(r"\b(curl|wget)\b[^;]*\|\s*(sudo\s+)?(ba|z|da)?sh\b"),
     "downloads and runs a script"),
    (re.compile(r"\b(wipefs|shred|sgdisk|fdisk|parted|cfdisk)\b"), "changes or wipes partitions/disks"),
    (re.compile(r"\bmv\b[^;|&]*\s/dev/null\b"), "moves data to /dev/null"),
]


def scan_command(cmd):
    """Return a list of human-readable reasons why a command looks dangerous."""
    reasons = []
    for rx, why in _WHOLE:
        if rx.search(cmd):
            reasons.append(why)
    for seg in re.split(r"[;&|\n]+", cmd):
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        while toks and toks[0] in ("sudo", "env", "nohup", "time"):
            toks = toks[1:]
        if toks and toks[0] == "rm":
            flags = [t for t in toks[1:] if t.startswith("-")]
            recursive = any(("r" in f.lstrip("-") or "R" in f.lstrip("-")) and not f.startswith("--")
                            for f in flags) or "--recursive" in flags
            args = [t for t in toks[1:] if not t.startswith("-")]
            if recursive and any(a.rstrip("/") in DANGEROUS_PATHS or a in DANGEROUS_PATHS
                                 for a in args):
                reasons.append("recursive delete of a system or home folder")
    seen, out = set(), []
    for r in reasons:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


def validate(d, source=None):
    """Return a cleaned profile dict or raise ValueError."""
    if not isinstance(d, dict):
        raise ValueError("profile must be a JSON object")
    name = d.get("name", "")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError("profile name must be 1-48 characters: letters, digits, _ . -")
    cmds = d.get("commands", [])
    if not isinstance(cmds, list) or len(cmds) > MAX_COMMANDS:
        raise ValueError("commands must be a list (max %d)" % MAX_COMMANDS)
    clean = []
    for c in cmds:
        if not isinstance(c, dict):
            raise ValueError("each command must be an object")
        title, cmd, note = (str(c.get(k, "")) for k in ("title", "cmd", "note"))
        if not cmd.strip():
            raise ValueError("a command is empty")
        if len(cmd) > 2000 or len(title) > 200 or len(note) > 500:
            raise ValueError("a command/title/note is too long")
        if "\x00" in cmd or "\n" in cmd or "\r" in cmd:
            raise ValueError("commands must be a single line")
        clean.append({"title": title.strip() or cmd.strip()[:60], "cmd": cmd.strip(),
                      "note": note.strip()})
    return {
        "name": name,
        "owner": str(d.get("owner", ""))[:64],
        "description": str(d.get("description", ""))[:500],
        "source": source or ("external" if d.get("source") == "external" else "local"),
        "commands": clean,
    }


def load_all(profile_dir):
    out = []
    try:
        names = sorted(os.listdir(profile_dir))
    except OSError:
        return out
    for fn in names:
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(profile_dir, fn), encoding="utf-8") as f:
                out.append(validate(json.load(f)))
        except (OSError, ValueError):
            continue
    return out
