"""Read-only checks for common login-loop causes."""
import glob
import os
import re
import shlex
import shutil
import stat

from . import common as C
from . import reserve

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"


class Check:
    def __init__(self, name, status, detail, fix=None):
        self.name, self.status, self.detail, self.fix = name, status, detail, fix or []


def check_space(env):
    out, seen = [], set()
    clean_id = "%s_clean" % env["pm"]
    for p in ("/", "/home", "/var", "/tmp", "/boot"):
        try:
            st = os.stat(p)
            vs = os.statvfs(p)
        except OSError:
            continue
        if st.st_dev in seen:
            continue
        seen.add(st.st_dev)
        total = vs.f_blocks * vs.f_frsize
        if total == 0:
            continue
        avail = vs.f_bavail * vs.f_frsize
        free = vs.f_bfree * vs.f_frsize
        pct = avail * 100.0 / total
        status = FAIL if (avail < 50 * C.MiB or pct < 2) else WARN if pct < 10 else OK
        detail = "%s free of %s (%.1f%%)" % (C.human(avail), C.human(total), pct)
        if free > avail:
            detail += "; %s kept for root" % C.human(free - avail)
        fix = []
        if status != OK:
            fix = ["disk_usage", "big_dirs_home", "big_dirs_root", "big_files", clean_id,
                   "journal_vacuum", "empty_trash"]
        out.append(Check("Disk space %s" % p, status, detail, fix))
        # inodes on the same filesystem
        if vs.f_files and vs.f_ffree * 100.0 / vs.f_files < 1:
            out.append(Check("Inodes %s" % p, FAIL,
                             "only %d inodes left: too many small files" % vs.f_ffree,
                             ["disk_usage", "big_dirs_home"]))
    return out


def check_tmp():
    try:
        st = os.stat("/tmp")
    except OSError as e:
        return Check("/tmp permissions", FAIL, "cannot read /tmp: %s" % e, ["tmp_show"])
    mode = stat.S_IMODE(st.st_mode)
    if mode != 0o1777:
        return Check("/tmp permissions", FAIL, "mode is %o, expected 1777 (sticky, world-writable)"
                     % mode, ["tmp_show", "tmp_sticky"])
    return Check("/tmp permissions", OK, "mode 1777")


def check_users():
    out = []
    users = C.human_users()
    if not users:
        return [Check("User accounts", INFO, "no regular user accounts found")]
    for p in users:
        problems = []
        try:
            if os.stat(p.pw_dir).st_uid != p.pw_uid:
                problems.append("home folder %s is not owned by %s" % (p.pw_dir, p.pw_name))
        except OSError as e:
            problems.append("cannot read home folder: %s" % e)
        for fn in (".Xauthority", ".ICEauthority"):
            f = os.path.join(p.pw_dir, fn)
            try:
                st = os.lstat(f)
            except OSError:
                continue
            if st.st_uid != p.pw_uid:
                problems.append("%s is owned by uid %d, not %s" % (fn, st.st_uid, p.pw_name))
        if problems:
            fix = ["home_show", "home_owner_fix", "xauth_show", "xauth_reset"]
            out.append(Check("User %s" % p.pw_name, FAIL, "; ".join(problems), fix))
        else:
            out.append(Check("User %s" % p.pw_name, OK, "home and X authority files look fine"))
    return out


def check_dm(env):
    unit = env["dm_unit"]
    rc, out = C.run(["systemctl", "is-active", unit])
    if rc == 127:
        return Check("Display manager", INFO, "systemctl not available (%s)" % out)
    state = out.strip().splitlines()[-1] if out.strip() else "unknown"
    name = "Display manager (%s)" % env["dm"]
    if state == "active":
        return Check(name, OK, "%s is active" % unit, ["dm_status", "dm_log_journal"])
    fix = ["dm_status", "dm_log_journal", "dm_log_lightdm", "xorg_log", "dm_restart"]
    return Check(name, FAIL, "%s is %s" % (unit, state), fix)


def check_reserve(cfg):
    size = reserve.total_status(cfg)
    if size > 0:
        return Check("Reserve space", INFO, "%s held at %s (can be released in Command list)"
                     % (C.human(size), cfg["reserve_path"]))
    return Check("Reserve space", WARN, "no reserve file; recovery is harder when the disk is full")


def check_disks():
    """Read-only scan of every connected filesystem. Never repairs."""
    from . import disks, files
    found = files.drives()
    if not found:
        return [Check("chkdsk", INFO, "no connected drives found")]
    out = []
    for drive in found:
        try:
            result = disks.scan(drive)
        except Exception as e:
            out.append(Check("chkdsk %s" % drive.get("path", "?"), WARN, "scan failed: %s" % e))
            continue
        detail = "; ".join(result.lines[1:4])[:220]
        status = FAIL if result.errors else OK
        if not result.errors:
            detail = "no disk errors found. " + detail
        out.append(Check("chkdsk %s" % drive.get("path", "?"), status, detail))
    return out


# ------------------------------------------------------------------ login hooks, sessions, startup files

SESSION_DIRS = ("/usr/share/xsessions", "/usr/share/wayland-sessions")
_KV = re.compile(r"^\s*([A-Za-z0-9_-]+)\s*=\s*(.*?)\s*$")


def _session_exists(name):
    name = name.strip()
    if name.endswith(".desktop"):
        name = name[:-8]
    return bool(name) and any(os.path.exists(os.path.join(d, name + ".desktop")) for d in SESSION_DIRS)


def _kv_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for n, line in enumerate(f, 1):
                if line.lstrip().startswith(("#", ";")):
                    continue
                m = _KV.match(line)
                if m:
                    yield n, m.group(1), m.group(2)
    except OSError:
        return


def _missing_exec(value):
    try:
        parts = shlex.split(value)
    except ValueError:
        return None
    if not parts or not parts[0].startswith("/"):
        return None
    p = parts[0]
    if not os.path.exists(p):
        return "missing"
    if os.path.isfile(p) and not os.access(p, os.X_OK):
        return "not executable"
    return None


def check_dm_hooks(env):
    dm = env["dm"]
    problems = []
    if dm == "lightdm":
        files = ["/etc/lightdm/lightdm.conf"] + sorted(glob.glob("/etc/lightdm/lightdm.conf.d/*.conf")) \
            + sorted(glob.glob("/usr/share/lightdm/lightdm.conf.d/*.conf"))
        for f in files:
            for n, k, v in _kv_lines(f):
                why = None
                if k.endswith("-script") or k == "session-wrapper":
                    why = _missing_exec(v)
                elif k in ("autologin-session", "user-session") and v and not _session_exists(v):
                    why = "session not installed"
                elif k == "greeter-session" and v and not os.path.exists("/usr/share/xgreeters/%s.desktop" % v):
                    why = "greeter not installed"
                if why:
                    problems.append("%s:%d %s=%s (%s)" % (f, n, k, v, why))
        fix = ["lightdm_hooks_show", "lightdm_conf_list", "lightdm_failsafe_move", "lightdm_snippet_move",
               "login_journal"]
    elif dm == "sddm":
        files = ["/etc/sddm.conf"] + sorted(glob.glob("/etc/sddm.conf.d/*.conf")) \
            + sorted(glob.glob("/usr/lib/sddm/sddm.conf.d/*.conf"))
        for f in files:
            for n, k, v in _kv_lines(f):
                if k in ("DisplayCommand", "DisplayStopCommand", "SessionCommand", "Current"):
                    why = _missing_exec(v) if k != "Current" else None
                    if why:
                        problems.append("%s:%d %s=%s (%s)" % (f, n, k, v, why))
        fix = ["sddm_conf_show", "login_journal"]
    elif dm == "gdm":
        for d in glob.glob("/etc/gdm3/*/") + glob.glob("/etc/gdm/*/"):
            for p in glob.glob(d + "*"):
                if os.path.islink(p) and not os.path.exists(p):
                    problems.append("%s is a broken link" % p)
        fix = ["gdm_conf_show", "login_journal"]
    else:
        return None
    name = "Login hooks and config (%s)" % dm
    if problems:
        return Check(name, FAIL, "%d broken: %s" % (len(problems), " | ".join(problems))[:400], fix)
    return Check(name, OK, "every hook script and session named in the config exists")


def check_sessions(env):
    out = []
    if env["dm"] != "unknown" and not any(glob.glob(d + "/*.desktop") for d in SESSION_DIRS):
        return [Check("Desktop sessions", FAIL, "no session files in /usr/share/xsessions or wayland-sessions",
                      ["session_show", "reinstall_apt"])]
    for p in C.human_users():
        bad = []
        for n, k, v in _kv_lines(os.path.join(p.pw_dir, ".dmrc")):
            if k == "Session" and v and not _session_exists(v):
                bad.append("~/.dmrc Session=%s is not installed" % v)
        for n, k, v in _kv_lines("/var/lib/AccountsService/users/" + p.pw_name):
            if k in ("XSession", "Session") and v and not _session_exists(v):
                bad.append("AccountsService %s=%s is not installed" % (k, v))
        if bad:
            out.append(Check("Default session of %s" % p.pw_name, FAIL, "; ".join(bad),
                             ["session_show", "session_set"]))
    if not out:
        out.append(Check("Default sessions", OK, "every saved default session is installed"))
    return out


def check_login_files():
    out = []
    shells = set()
    try:
        with open("/etc/shells", encoding="utf-8") as f:
            shells = {l.strip() for l in f if l.strip().startswith("/")}
    except OSError:
        pass
    bash = shutil.which("bash")
    for p in C.human_users():
        problems, syntax = [], []
        sh = p.pw_shell
        if not os.path.exists(sh):
            problems.append("login shell %s does not exist" % sh)
        elif shells and sh not in shells:
            problems.append("login shell %s is not listed in /etc/shells" % sh)
        try:
            mode = stat.S_IMODE(os.stat(p.pw_dir).st_mode)
            if (mode & 0o700) != 0o700:
                problems.append("home folder mode is %o (owner needs rwx)" % mode)
        except OSError:
            pass
        wrong = []
        for sub in (".cache", ".config", ".local", ".local/share", ".ICEauthority", ".Xauthority"):
            f = os.path.join(p.pw_dir, sub)
            try:
                if os.lstat(f).st_uid != p.pw_uid:
                    wrong.append(sub)
            except OSError:
                continue
        if wrong:
            problems.append("not owned by %s: %s" % (p.pw_name, ", ".join(wrong)))
        if bash:
            for fn in (".profile", ".bash_profile", ".bashrc", ".xprofile", ".xsessionrc", ".xsession"):
                f = os.path.join(p.pw_dir, fn)
                if os.path.isfile(f):
                    rc, msg = C.run([bash, "-n", f], timeout=5)
                    if rc != 0 and rc != 127:
                        syntax.append(fn)
        if syntax:
            problems.append("syntax error in " + ", ".join(syntax))
        if problems:
            out.append(Check("Login files of %s" % p.pw_name, FAIL, "; ".join(problems),
                             ["shell_show", "shell_set_bash", "dotdirs_show", "dotdirs_owner_fix",
                              "startup_syntax", "startup_move", "xsession_errors"]))
    if not out:
        out.append(Check("Login files", OK, "login shell, home ownership and startup scripts look fine"))
    return out


def check_readonly():
    bad = []
    try:
        with open("/proc/mounts", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 4 and parts[1] in ("/", "/home", "/var", "/tmp") \
                        and "ro" in parts[3].split(","):
                    bad.append(parts[1])
    except OSError:
        return None
    if bad:
        return Check("Read-only disks", FAIL, "mounted read-only: %s (login cannot write)" % ", ".join(bad),
                     ["ro_show", "remount_rw", "disk_usage"])
    return Check("Read-only disks", OK, "/, /home, /var and /tmp are writable")


def check_nologin():
    found = [p for p in ("/etc/nologin", "/run/nologin") if os.path.exists(p)]
    if found:
        return Check("nologin file", WARN, "%s exists: only root can log in" % ", ".join(found), ["nologin_move"])
    return None


def check_packages(env):
    out = []
    try:
        if env["pm"] == "apt" and os.listdir("/var/lib/dpkg/updates"):
            out.append(Check("Interrupted package setup", WARN,
                             "dpkg was interrupted; packages may be half-installed",
                             ["dpkg_audit", "pkg_dpkg_configure", "apt_fix_broken"]))
    except OSError:
        pass
    exes = {"lightdm": ["lightdm"], "gdm": ["gdm3", "gdm"], "sddm": ["sddm"], "lxdm": ["lxdm"]}.get(env["dm"])
    if exes and not any(shutil.which(x, path="/usr/sbin:/usr/bin:/sbin:/bin") for x in exes):
        out.append(Check("Display manager program", FAIL, "%s is not installed (program not found)" % env["dm"],
                         ["backup_verify", "reinstall_" + env["pm"]]))
    return out


def check_fstab():
    bad = []
    try:
        with open("/etc/fstab", encoding="utf-8") as f:
            for line in f:
                if line.lstrip().startswith("#") or not line.strip():
                    continue
                parts = line.split()
                if len(parts) < 4 or "nofail" in parts[3] or "noauto" in parts[3]:
                    continue
                dev = parts[0]
                m = re.match(r"^(UUID|LABEL|PARTUUID|PARTLABEL)=(.+)$", dev)
                if m:
                    kind = {"UUID": "by-uuid", "LABEL": "by-label", "PARTUUID": "by-partuuid",
                            "PARTLABEL": "by-partlabel"}[m.group(1)]
                    if not os.path.exists("/dev/disk/%s/%s" % (kind, m.group(2).strip('"'))):
                        bad.append("%s (%s)" % (dev, parts[1]))
    except OSError:
        return None
    if bad:
        return Check("fstab entries", WARN, "disk not found: %s" % ", ".join(bad), ["fstab_show", "ro_show"])
    return Check("fstab entries", OK, "every fstab disk is present")


def check_xorg_conf():
    if os.path.exists("/etc/X11/xorg.conf"):
        return Check("Custom xorg.conf", WARN, "/etc/X11/xorg.conf exists; an old driver setting can stop X",
                     ["xorg_conf_show", "xorg_conf_move", "gpu_show", "xorg_log"])
    return None


def check_failed_units():
    rc, out = C.run(["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"])
    if rc != 0:
        return None
    names = [l.split()[0] for l in out.splitlines()
             if l.strip() and l.split()[0].endswith((".service", ".socket", ".mount", ".timer", ".target"))]
    if names:
        return Check("Failed services", WARN, "%d failed: %s" % (len(names), ", ".join(names[:6])),
                     ["failed_units", "boot_errors", "login_journal"])
    return Check("Failed services", OK, "no failed services")


def check_profile_d():
    bash = shutil.which("bash")
    if not bash:
        return None
    bad = []
    for f in ["/etc/profile"] + sorted(glob.glob("/etc/profile.d/*.sh")):
        if os.path.isfile(f):
            rc, _ = C.run([bash, "-n", f], timeout=5)
            if rc not in (0, 127):
                bad.append(f)
    if bad:
        return Check("System login scripts", FAIL, "syntax error in " + ", ".join(bad), ["etc_profile_syntax"])
    return Check("System login scripts", OK, "/etc/profile and /etc/profile.d parse fine")


def check_xlocks():
    stale = []
    for f in glob.glob("/tmp/.X*-lock"):
        try:
            with open(f) as fh:
                pid = int(fh.read().strip() or 0)
        except (OSError, ValueError):
            continue
        if pid and not os.path.exists("/proc/%d" % pid):
            stale.append(os.path.basename(f))
    if stale:
        return Check("Stale X lock files", WARN, "no process for: " + ", ".join(stale), ["xlock_show", "xlock_clean"])
    return None


def _safe(fn, *a):
    try:
        r = fn(*a)
    except Exception as e:  # a failing check must never stop the scan
        return [Check(getattr(fn, "__name__", "check"), INFO, "check could not run: %s" % e)]
    if r is None:
        return []
    return r if isinstance(r, list) else [r]


def run_all(env, cfg):
    checks = []
    checks += check_space(env)
    checks.append(check_tmp())
    checks += check_users()
    checks.append(check_dm(env))
    checks += _safe(check_dm_hooks, env)
    checks += _safe(check_packages, env)
    checks += _safe(check_readonly)
    checks += _safe(check_sessions, env)
    checks += _safe(check_login_files)
    checks += _safe(check_nologin)
    checks += _safe(check_profile_d)
    checks += _safe(check_fstab)
    checks += _safe(check_xorg_conf)
    checks += _safe(check_xlocks)
    checks += _safe(check_failed_units)
    checks.append(check_reserve(cfg))
    checks += check_disks()
    return checks
