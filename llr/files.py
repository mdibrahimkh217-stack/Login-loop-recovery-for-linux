"""File manager backend (no curses here)."""
import hashlib
import json
import os
import shutil
import subprocess
import time

from . import common as C

RED = ("/etc", "/usr", "/boot", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32",
       "/var/lib/dpkg", "/var/lib/rpm", "/var/lib/pacman", "/var/lib/apt", "/proc", "/sys",
       "/dev", "/run")
YELLOW = ("/var", "/opt", "/srv", "/root", "/snap")
HOME_SENSITIVE = (".ssh", ".gnupg", ".Xauthority", ".ICEauthority", ".local/share/keyrings")


def _under(path, base):
    return path == base or path.startswith(base.rstrip("/") + "/")


def zone(path):
    """Return (level, reason): 0 normal, 1 careful, 2 protected system area."""
    parent, name = os.path.split(os.path.abspath(path))
    p = os.path.join(os.path.realpath(parent), name)
    if p == "/home" or os.path.dirname(p) == "/home":
        return 2, "this is a home folder (all of a user's files)"
    for base in RED:
        if _under(p, base):
            return 2, "%s is a protected system area" % base
    for h in C.human_users():
        for s in HOME_SENSITIVE:
            if _under(p, os.path.join(h.pw_dir, s)):
                return 1, "%s holds login or key data" % s
    for base in YELLOW:
        if _under(p, base):
            return 1, "%s holds system or service data" % base
    return 0, ""


def fs_free(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def list_dir(path):
    out = []
    with os.scandir(path) as it:
        for e in it:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            is_link = e.is_symlink()
            out.append({"name": e.name, "path": e.path, "is_dir": (not is_link) and e.is_dir(
                follow_symlinks=False), "is_link": is_link, "size": st.st_size,
                "mode": st.st_mode, "uid": st.st_uid, "mtime": st.st_mtime})
    out.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    return out


def tree_size(path, same_dev=True, max_seconds=None):
    """Disk usage of a file or folder in bytes. Returns (bytes, partial)."""
    deadline = time.time() + max_seconds if max_seconds else None
    try:
        st = os.lstat(path)
    except OSError:
        return 0, False
    total = st.st_blocks * 512
    if not os.path.isdir(path) or os.path.islink(path):
        return total, False
    dev = st.st_dev
    stack = [path]
    while stack:
        if deadline and time.time() > deadline:
            return total, True
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        s = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    total += s.st_blocks * 512
                    if e.is_dir(follow_symlinks=False) and (not same_dev or s.st_dev == dev):
                        stack.append(e.path)
        except OSError:
            continue
    return total, False


# --------------------------------------------------------------- operations

def unique_dest(dst_dir, name):
    cand = os.path.join(dst_dir, name)
    if not os.path.lexists(cand):
        return cand
    base, ext = os.path.splitext(name)
    i = 1
    while True:
        cand = os.path.join(dst_dir, "%s (%d)%s" % (base, i, ext))
        if not os.path.lexists(cand):
            return cand
        i += 1


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _same_file(a, b):
    sa, sb = os.lstat(a), os.lstat(b)
    if os.path.islink(a) or os.path.islink(b):
        return os.path.islink(a) and os.path.islink(b) and os.readlink(a) == os.readlink(b)
    if sa.st_size != sb.st_size:
        return False
    if sa.st_size <= 16 * C.MiB:
        return _sha(a) == _sha(b)
    return True


def verify_copy(src, dst):
    if os.path.isdir(src) and not os.path.islink(src):
        if not os.path.isdir(dst):
            return False
        names_a, names_b = sorted(os.listdir(src)), sorted(os.listdir(dst))
        if names_a != names_b:
            return False
        return all(verify_copy(os.path.join(src, n), os.path.join(dst, n)) for n in names_a)
    return _same_file(src, dst)


def delete_item(path):
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)


def copy_item(src, dst_dir):
    src = src.rstrip("/") or "/"
    real_src, real_dst = os.path.realpath(src), os.path.realpath(dst_dir)
    if os.path.isdir(src) and not os.path.islink(src) and _under(real_dst, real_src):
        raise OSError("cannot copy a folder into itself")
    dst = unique_dest(dst_dir, os.path.basename(src))
    try:
        if os.path.islink(src):
            os.symlink(os.readlink(src), dst)
        elif os.path.isdir(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst)
    except Exception:
        if os.path.lexists(dst):
            try:
                delete_item(dst)
            except OSError:
                pass
        raise
    return dst


def move_item(src, dst_dir):
    """Same filesystem: rename. Otherwise copy, verify, then remove the source."""
    src = src.rstrip("/") or "/"
    if os.lstat(src).st_dev == os.stat(dst_dir).st_dev:
        real_src, real_dst = os.path.realpath(src), os.path.realpath(dst_dir)
        if os.path.isdir(src) and _under(real_dst, real_src):
            raise OSError("cannot move a folder into itself")
        dst = unique_dest(dst_dir, os.path.basename(src))
        os.rename(src, dst)
        return dst, "moved (same disk: no space freed)"
    dst = copy_item(src, dst_dir)
    if not verify_copy(src, dst):
        raise OSError("verification failed; source kept: %s" % src)
    delete_item(src)
    return dst, "copied, verified, source removed"


# ------------------------------------------------------------------- drives

def drives():
    rc, out = C.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,TYPE,FSTYPE,MOUNTPOINT,LABEL,RM"])
    if rc != 0:
        return []
    try:
        data = json.loads(out)
    except ValueError:
        return []
    res = []

    def walk(devs):
        for d in devs:
            fst = d.get("fstype")
            if fst and d.get("type") != "loop" and fst not in (
                    "swap", "LVM2_member", "crypto_LUKS", "linux_raid_member"):
                res.append({"path": d.get("path") or "/dev/" + d.get("name", "?"),
                            "size": int(d.get("size") or 0), "fstype": fst,
                            "mount": d.get("mountpoint"), "label": d.get("label") or "",
                            "removable": bool(d.get("rm"))})
            walk(d.get("children") or [])

    walk(data.get("blockdevices", []))
    return res


def mount_dev(dev):
    mp = "/mnt/llr/" + os.path.basename(dev)
    try:
        os.makedirs(mp, exist_ok=True)
    except OSError as e:
        return False, str(e)
    rc, out = C.run(["mount", dev, mp], timeout=60)
    return (rc == 0), (mp if rc == 0 else out)
