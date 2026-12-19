"""Safe disk scan (no repair) and an explicit repair used only after a second confirmation.

Diagnosis uses scan() and never calls repair(). The Chkdsk menu calls repair() only
after the user has already confirmed the scan and then confirmed the repair.
"""
import os
import re
import shutil
import subprocess

ERR_RE = re.compile(
    r"(I/O error|medium error|Buffer I/O error|corrupt|Filesystem errors|"
    r"UNCORRECTED|bad block|read error|FAILED!)",
    re.I,
)
MOUNTED_RE = re.compile(r"is mounted|mounted or opened|WARNING!!! .*mounted", re.I)
LIVE_MOUNTS = {"/", "/boot", "/boot/efi", "/usr", "/var", "/etc", "/bin", "/sbin", "/lib", "/lib64"}


class Scan:
    def __init__(self, errors, lines):
        self.errors = errors
        self.lines = lines


def _run(args, timeout):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timed out after %ss (not treated as a disk error by itself)" % timeout
    except OSError as e:
        return 127, str(e)


def parent_disk(path):
    base = os.path.basename(path or "")
    m = re.match(r"^(nvme\d+n\d+|mmcblk\d+|loop\d+|vd[a-z]+|sd[a-z]+|hd[a-z]+|xvd[a-z]+)", base)
    if not m:
        return path
    return "/dev/" + m.group(1)


def root_device():
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "/":
                    return parts[0]
    except OSError:
        return ""
    return ""


def _smart(dev):
    if not shutil.which("smartctl"):
        return False, "smartctl is not installed; SMART health was not checked"
    target = parent_disk(dev) or dev
    rc, out = _run(["smartctl", "-H", target], 25)
    last = out.splitlines()[-1] if out else ("smartctl exit %s" % rc)
    failed = False
    if re.search(r"(test result:\s*FAILED|Health Status:\s*FAILED)", out or "", re.I):
        failed = True
    elif re.search(r"(test result:\s*PASSED|Health Status:\s*OK)", out or "", re.I):
        failed = False
    elif rc & 8:
        failed = True
    return failed, "SMART %s: %s" % (target, last[:160])


def _kernel_hits(dev):
    name = os.path.basename(dev)
    parent = os.path.basename(parent_disk(dev) or dev)
    rc, out = _run(["dmesg", "-T", "-l", "err,crit,alert,emerg"], 8)
    if rc != 0:
        rc, out = _run(["dmesg", "--level=err,crit,alert,emerg"], 8)
    if rc != 0 or not out:
        return []
    hits = []
    for line in out.splitlines()[-400:]:
        if name in line or (parent and parent in line):
            if ERR_RE.search(line) or "I/O" in line:
                hits.append(line.strip()[:180])
    return hits[-8:]


def _readonly_fsck(dev, fstype):
    fstype = fstype or ""
    if fstype == "xfs" and shutil.which("xfs_repair"):
        return _run(["xfs_repair", "-n", dev], 90) + ("xfs_repair -n",)
    if fstype == "btrfs" and shutil.which("btrfs"):
        return _run(["btrfs", "check", "--readonly", dev], 90) + ("btrfs check --readonly",)
    if fstype == "ntfs" and shutil.which("ntfsfix"):
        return _run(["ntfsfix", "--no-action", dev], 90) + ("ntfsfix --no-action",)
    if not shutil.which("fsck"):
        return 127, "fsck is not installed", "fsck"
    return _run(["fsck", "-n", dev], 90) + ("fsck -n",)


def _fs_problem(rc, out, tool=""):
    out = out or ""
    if rc == 124:
        return False, out
    if rc == 127:
        return False, out.strip()[:200] or "checker not available"
    if MOUNTED_RE.search(out) and not (rc & 4) and not ERR_RE.search(out):
        return False, "filesystem is mounted; full check was not completed (not counted as a disk error)"
    if rc == 0:
        return False, "read-only filesystem check found no errors"
    if tool.startswith("xfs_repair") or tool.startswith("btrfs"):
        return True, "read-only check reported a problem (exit %s)" % rc
    if tool.startswith("ntfsfix"):
        if ERR_RE.search(out) or "corrupt" in out.lower():
            return True, "read-only check reported a problem (exit %s)" % rc
        return False, "NTFS check finished (exit %s); a dirty flag alone is not treated as a disk error" % rc
    if (rc & 4) or ERR_RE.search(out):
        return True, "read-only check reported a problem (exit %s)" % rc
    if rc & 8 or rc & 16:
        return False, "checker could not run (exit %s); this is not by itself a disk error" % rc
    if "error" in out.lower() and not MOUNTED_RE.search(out):
        return True, "read-only check reported a problem (exit %s)" % rc
    return False, "read-only check finished (exit %s)" % rc


def scan(drive):
    """Read-only. Never repairs, never unmounts."""
    dev = drive.get("path") or ""
    lines = ["%s  %s  %s" % (dev, drive.get("fstype") or "?",
                             drive.get("mount") or "not mounted")]
    errors = False
    failed, smart_msg = _smart(dev)
    lines.append(smart_msg)
    if failed:
        errors = True
    hits = _kernel_hits(dev)
    if hits:
        errors = True
        lines.append("Kernel error log mentions this drive:")
        lines.extend("  " + hit for hit in hits)
    else:
        lines.append("No recent kernel I/O errors for this drive.")
    rc, out, tool = _readonly_fsck(dev, drive.get("fstype") or "")
    bad, msg = _fs_problem(rc, out, tool)
    lines.append("%s: %s" % (tool, msg))
    tail = [ln for ln in (out or "").splitlines() if ln.strip()][-8:]
    lines.extend(tail)
    if bad:
        errors = True
    return Scan(errors, lines)


def live_system_mount(drive):
    mount = drive.get("mount") or ""
    if mount in LIVE_MOUNTS:
        return True
    root = root_device()
    dev = drive.get("path") or ""
    if root and dev and os.path.realpath(dev) == os.path.realpath(root):
        return True
    return False


def repair(drive):
    """Change the filesystem. Caller must already have a second confirmation and a password.

    Refuses the running system disk. Other mounted drives are unmounted, checked, then
    mounted again. Returns (ok, lines).
    """
    dev = drive.get("path") or ""
    mount = drive.get("mount") or ""
    fstype = drive.get("fstype") or ""
    if live_system_mount(drive):
        where = mount or dev
        return False, [
            "This drive is in use by the running system (%s)." % where,
            "It was not repaired. Use the recovery boot menu to check it offline.",
        ]
    remount = None
    if mount:
        rc, out = _run(["umount", mount], 60)
        if rc != 0:
            return False, ["Could not unmount %s." % mount, out, "The disk was not repaired."]
        remount = (dev, mount)
    try:
        if fstype == "xfs" and shutil.which("xfs_repair"):
            rc, out = _run(["xfs_repair", dev], 600)
            ok = rc == 0
        elif fstype == "btrfs" and shutil.which("btrfs"):
            rc, out = _run(["btrfs", "check", "--repair", dev], 600)
            ok = rc == 0
        elif fstype == "ntfs" and shutil.which("ntfsfix"):
            rc, out = _run(["ntfsfix", dev], 300)
            ok = rc == 0
        elif shutil.which("fsck"):
            rc, out = _run(["fsck", "-y", dev], 600)
            ok = rc in (0, 1, 2)
        else:
            return False, ["fsck is not installed. The disk was not repaired."]
        lines = [ln for ln in (out or "").splitlines() if ln.strip()][-20:]
        lines.append("Repair finished with exit code %s." % rc)
        if not ok:
            lines.append("The checker reported that the repair did not fully succeed.")
        return ok, lines
    finally:
        if remount:
            _run(["mount", remount[0], remount[1]], 60)
