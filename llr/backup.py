"""llr-backup: save display-manager packages offline, and verify them later."""
import argparse
import hashlib
import os
import subprocess
import sys

from . import common as C

PKG_CANDIDATES = {
    "lightdm": ["lightdm", "lightdm-gtk-greeter", "slick-greeter", "unity-greeter"],
    "gdm": ["gdm3", "gdm"],
    "sddm": ["sddm"],
    "lxdm": ["lxdm"],
    "slim": ["slim"],
    "xdm": ["xdm"],
}
EXTS = (".deb", ".rpm", ".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz")


def _ok(args):
    try:
        return subprocess.run(args, capture_output=True, text=True).returncode == 0
    except OSError:
        return False


def installed(pm, name):
    if pm == "apt":
        try:
            r = subprocess.run(["dpkg-query", "-W", "-f=${Status}", name], capture_output=True, text=True)
            return r.returncode == 0 and "install ok installed" in r.stdout
        except OSError:
            return False
    if pm in ("dnf", "zypper"):
        return _ok(["rpm", "-q", name])
    if pm == "pacman":
        return _ok(["pacman", "-Q", name])
    return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def package_files(directory):
    out = []
    for root, _dirs, names in os.walk(directory):
        for n in names:
            if n.endswith(EXTS):
                out.append(os.path.relpath(os.path.join(root, n), directory))
    return sorted(out)


def download_cmd(pm, pkg, directory):
    if pm == "apt":
        return ["apt-get", "download", pkg], directory
    if pm == "dnf":
        return ["dnf", "download", "--destdir", directory, pkg], None
    if pm == "pacman":
        return ["pacman", "-Sw", "--noconfirm", "--cachedir", directory, pkg], None
    if pm == "zypper":
        return ["zypper", "--pkg-cache-dir", directory, "install", "--download-only", "-y", pkg], None
    return None, None


def do_backup(directory, pkgs=None):
    env = C.detect_env()
    pm = env["pm"]
    directory = os.path.abspath(directory)
    os.makedirs(directory, exist_ok=True)
    if not pkgs:
        pkgs = [p for p in PKG_CANDIDATES.get(env["dm"], []) if installed(pm, p)]
    if not pkgs:
        print("No display-manager package found for '%s' (package manager: %s)." % (env["dm"], pm))
        return 2
    print("Package manager: %s   Display manager: %s" % (pm, env["dm"]))
    for pkg in pkgs:
        argv, cwd = download_cmd(pm, pkg, directory)
        if not argv:
            print("Unsupported package manager: " + pm)
            return 2
        print("\n== %s ==\n$ %s" % (pkg, " ".join(argv)))
        sys.stdout.flush()
        rc = subprocess.call(argv, cwd=cwd)
        if rc != 0:
            print("WARNING: download of %s failed (exit %d)" % (pkg, rc))
    found = package_files(directory)
    if not found:
        print("No package files were saved.")
        return 3
    os.makedirs(C.CONF_DIR, exist_ok=True)
    with open(C.MANIFEST_PATH, "w", encoding="utf-8") as f:
        f.write("# dir %s\n" % directory)
        for rel in found:
            f.write("%s  %s\n" % (sha256(os.path.join(directory, rel)), rel))
    os.chmod(C.MANIFEST_PATH, 0o644)  # checksums are not secret; root-owned so others cannot edit
    cfg = C.load_config()
    cfg["backup_dir"] = directory
    C.write_json_atomic(C.CONFIG_PATH, cfg)
    print("\nSaved %d file(s). Checksums: %s" % (len(found), C.MANIFEST_PATH))
    return 0


def verify():
    try:
        with open(C.MANIFEST_PATH, encoding="utf-8") as f:
            lines = [l.rstrip("\n") for l in f if l.strip()]
    except FileNotFoundError:
        print("No checksum list found at %s. Create the backup first." % C.MANIFEST_PATH)
        return 2
    except PermissionError:
        print("The checksum list exists but this user cannot read it (%s). Run verify as root." % C.MANIFEST_PATH)
        return 4
    except OSError as e:
        print("Cannot read the checksum list: %s" % e)
        return 2
    directory = C.load_config().get("backup_dir", "")
    if lines and lines[0].startswith("# dir "):
        directory = lines[0][6:]
        lines = lines[1:]
    bad = 0
    for l in lines:
        digest, _, rel = l.partition("  ")
        p = os.path.join(directory, rel)
        if not os.path.exists(p):
            print("MISSING  " + rel)
            bad += 1
        elif sha256(p) != digest:
            print("CHANGED  " + rel)
            bad += 1
        else:
            print("OK       " + rel)
    if not lines:
        print("The checksum list is empty.")
        return 3
    print("Backup is intact." if not bad else "%d problem(s): do NOT install from this folder." % bad)
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="llr-backup")
    ap.add_argument("--dir", help="folder to save packages into")
    ap.add_argument("--pkgs", help="comma-separated package names (default: detected)")
    ap.add_argument("--verify", action="store_true", help="verify the saved packages")
    a = ap.parse_args(argv)
    if a.verify:
        return verify()
    if not a.dir:
        ap.error("--dir is required (or use --verify)")
    if os.geteuid() != 0:
        print("Run as root (the GUI uses pkexec).")
        return 1
    return do_backup(a.dir, [p for p in (a.pkgs or "").split(",") if p.strip()] or None)


if __name__ == "__main__":
    sys.exit(main())
