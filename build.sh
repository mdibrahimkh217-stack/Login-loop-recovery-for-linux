#!/bin/sh
# Builds login-loop-recovery_<version>_all.deb next to this folder. Usage: ./build.sh   (./build.sh zip makes the source zip instead)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(dirname "$HERE")
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/llr/common.py")
FULL="login-loop-recovery-v$VER"
if [ "$1" = "zip" ]; then
    Z=$(mktemp -d); trap 'rm -rf "$Z"' EXIT
    cp -r "$HERE" "$Z/$FULL"
    find "$Z/$FULL" -name __pycache__ -prune -exec rm -rf {} +
    rm -f "$OUT/$FULL.zip"; (cd "$Z" && zip -rq "$OUT/$FULL.zip" "$FULL"); echo "Made $OUT/$FULL.zip"; exit 0
fi
command -v dpkg-deb >/dev/null || { echo "dpkg-deb not found"; exit 1; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
P="$T/pkg"
mkdir -p "$P/DEBIAN" "$P/opt/llr" "$P/usr/bin" "$P/lib/systemd/system" \
         "$P/usr/share/polkit-1/actions" "$P/usr/share/applications" "$P/usr/share/icons/hicolor/scalable/apps" "$P/etc/grub.d" "$P/usr/share/doc/login-loop-recovery"
cp -r "$HERE/llr" "$HERE/bin" "$P/opt/llr/"
find "$P/opt/llr" -name __pycache__ -prune -exec rm -rf {} +
chmod 755 "$P"/opt/llr/bin/*
for b in llr-tui llr-gui llr-backup llr-config-write; do ln -s "/opt/llr/bin/$b" "$P/usr/bin/$b"; done
mkdir -p "$T/pk"; cp "$HERE"/packaging/* "$T/pk/"; sed -i "s/@VERSION@/$VER/g" "$T"/pk/*
install -m 644 "$T/pk/llr-tui.service" "$T/pk/llr-tui-recovery.service" "$T/pk/llr-recovery.target" "$P/lib/systemd/system/"
install -m 644 "$T/pk/org.llr.policy" "$P/usr/share/polkit-1/actions/org.llr.policy"
install -m 644 "$T/pk/llr-gui.desktop" "$P/usr/share/applications/llr-gui.desktop"
install -m 644 "$HERE/packaging/llr.svg" "$P/usr/share/icons/hicolor/scalable/apps/llr.svg"
install -m 755 "$T/pk/45_llr_recovery" "$P/etc/grub.d/45_llr_recovery"
install -m 644 "$HERE/README.md" "$P/usr/share/doc/login-loop-recovery/README.md"
cat > "$P/DEBIAN/control" <<CTL
Package: login-loop-recovery
Version: $VER
Section: admin
Priority: optional
Architecture: all
Depends: python3, util-linux, coreutils, libpam0g
Recommends: python3-pyside6.qtwidgets | python3-pyside6
Replaces: llr, log-in-loop-recovery
Conflicts: llr, log-in-loop-recovery
Maintainer: Login Loop Recovery <noreply@localhost>
Description: Login Loop Recovery v$VER
 Recovery console on tty8 (Ctrl+Alt+F8) with a reserved disk-space file,
 file manager and ready-made fix commands for login loops.
CTL
printf '/etc/llr/config.json\n' > "$P/DEBIAN/conffiles.tmp"; rm "$P/DEBIAN/conffiles.tmp"
cat > "$P/DEBIAN/postinst" <<'PI'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    mkdir -p /etc/llr/profiles /var/lib/llr /var/log/llr
    chmod 755 /etc/llr /etc/llr/profiles /var/lib/llr
    python3 - <<'PY' || true
import os, sys
sys.path.insert(0, "/opt/llr")
from llr import common as C, reserve
cfg = C.load_config()
if not os.path.exists(C.CONFIG_PATH):
    C.write_json_atomic(C.CONFIG_PATH, cfg)
try:
    reserve.create_for_config(cfg)
except Exception as e:
    print("reserve not created:", e)
PY
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications || true
    if [ -d /etc/grub.d ]; then
        if command -v update-grub >/dev/null 2>&1; then update-grub || true
        elif command -v grub2-mkconfig >/dev/null 2>&1; then grub2-mkconfig -o /boot/grub2/grub.cfg || true; fi
    fi
    if [ -d /run/systemd/system ]; then
        systemctl daemon-reload || true
        systemctl enable llr-tui.service || true
        systemctl restart llr-tui.service || true
    fi
fi
exit 0
PI
cat > "$P/DEBIAN/prerm" <<'PR'
#!/bin/sh
if [ -d /run/systemd/system ] && { [ "$1" = remove ] || [ "$1" = upgrade ]; }; then
    [ "$1" = remove ] && systemctl disable llr-tui.service || true
    systemctl stop llr-tui.service || true
fi
exit 0
PR
cat > "$P/DEBIAN/postrm" <<'PO'
#!/bin/sh
if [ "$1" = remove ] || [ "$1" = purge ]; then
    if [ -d /etc/grub.d ] && command -v update-grub >/dev/null 2>&1; then update-grub || true; fi
    [ -d /run/systemd/system ] && systemctl daemon-reload || true
fi
exit 0
PO
chmod 755 "$P/DEBIAN/postinst" "$P/DEBIAN/prerm" "$P/DEBIAN/postrm"
dpkg-deb --root-owner-group --build "$P" "$OUT/login-loop-recovery_${VER}_all.deb" >/dev/null
echo "Made $OUT/login-loop-recovery_${VER}_all.deb"
