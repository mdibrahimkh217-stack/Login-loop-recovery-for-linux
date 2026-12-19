"""A pre-allocated file that can be released when the disk is full, so the
recovery tool itself can still write logs and temporary data."""
import errno
import os
import shutil

from .common import MiB, MIN_RESERVE_MB, FREE_KEEP_RATIO


def check_path(path):
    if not isinstance(path, str) or not os.path.isabs(path) or "\x00" in path:
        raise ValueError("reserve path must be absolute")
    if not path.endswith(".llr-reserve"):
        raise ValueError("reserve file name must end with .llr-reserve")
    return os.path.normpath(path)


def status(path):
    """Bytes actually allocated on disk (0 if there is no reserve)."""
    try:
        return os.stat(path).st_blocks * 512
    except OSError:
        return 0


def create(path, mb):
    path = check_path(path)
    need = int(mb) * MiB
    if need <= 0:
        release(path)
        return 0
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True, mode=0o755)
    cur = status(path)
    if cur >= need and cur < need + 2 * MiB:
        return cur
    if need > shutil.disk_usage(d).free + cur:
        raise OSError(errno.ENOSPC, "not enough free space for a reserve of %d MB" % mb)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        os.ftruncate(fd, 0)
        try:
            os.posix_fallocate(fd, 0, need)
        except (OSError, AttributeError):  # filesystem without fallocate: write zeros
            chunk = b"\0" * MiB
            for _ in range(int(mb)):
                os.write(fd, chunk)
        os.fsync(fd)
    finally:
        os.close(fd)
    return status(path)


def shrink(path, nbytes):
    path = check_path(path)
    size = os.path.getsize(path)
    os.truncate(path, max(0, size - nbytes))
    return min(size, nbytes)


def release(path):
    path = check_path(path)
    freed = status(path)
    try:
        os.unlink(path)
    except FileNotFoundError:
        return 0
    return freed


def all_paths(cfg):
    """Reserve files that apply: root, and /home when it is a separate mount."""
    out = [cfg["reserve_path"]]
    if os.path.ismount("/home") and cfg.get("reserve_home_path"):
        out.append(cfg["reserve_home_path"])
    return out


def effective_mb(wanted_mb, free_bytes, current_bytes=0):
    """Size to really reserve. The user's wish is raised to the fixed minimum.
    If the disk can not hold it, keep 10% of the free space free and use the rest."""
    wanted = max(int(wanted_mb), MIN_RESERVE_MB)
    free_mb = (free_bytes + current_bytes) / MiB
    if free_mb >= wanted * (1 + FREE_KEEP_RATIO):
        return wanted
    return max(0, int(free_mb * (1 - FREE_KEEP_RATIO)))


def create_for_config(cfg):
    """Create/refresh every reserve. Returns a list of (path, wanted_mb, got_bytes)."""
    res = []
    for path in all_paths(cfg):
        d = os.path.dirname(check_path(path))
        os.makedirs(d, exist_ok=True, mode=0o755)
        cur = status(path)
        mb = effective_mb(cfg["reserve_mb"], shutil.disk_usage(d).free, cur)
        res.append((path, max(int(cfg["reserve_mb"]), MIN_RESERVE_MB), create(path, mb)))
    return res


def release_all(cfg):
    freed = 0
    for path in all_paths(cfg):
        freed += release(path)
    return freed


def total_status(cfg):
    return sum(status(p) for p in all_paths(cfg))


def describe(cfg):
    """Human-readable lines: which reserve file exists on which partition."""
    from .common import human
    lines = []
    for label, key, is_home in (("/ (root)", "reserve_path", False), ("/home", "reserve_home_path", True)):
        if is_home and not os.path.ismount("/home"):
            lines.append("/home is not a separate partition, so there is no extra reserve (the root reserve covers it)")
            continue
        path = cfg.get(key, "")
        size = status(path) if path else 0
        lines.append("%s: %s  [%s]" % (label, human(size) if size else "no file yet", path))
    return lines
