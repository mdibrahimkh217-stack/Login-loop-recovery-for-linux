<div align="center">

# 🛟 Login Loop Recovery

**A tiny recovery console for Linux login loops — for when the disk is full and your desktop just keeps bouncing you back to the login screen.**

![version](https://img.shields.io/badge/version-0.3.14-blue)
![platform](https://img.shields.io/badge/platform-Linux-lightgrey)
![display manager](https://img.shields.io/badge/display%20manager-LightDM%20%2F%20X11-green)
![GUI](https://img.shields.io/badge/GUI-PySide6-informational)

</div>

---

## 📸 Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/tui-home.png" width="280" alt="Recovery console home menu"><br><sub><b>Recovery console</b> · home menu</sub></td>
    <td align="center"><img src="docs/screenshots/tui-command-book.png" width="280" alt="Command list"><br><sub><b>Command Book</b> · green = safe, yellow = changes something</sub></td>
    <td align="center"><img src="docs/screenshots/tui-help.png" width="280" alt="Built-in help"><br><sub><b>Built-in Help</b></sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/gui-reserve.png" width="280" alt="GUI reserve space tab"><br><sub><b>GUI</b> · Reserve space (dark mode)</sub></td>
    <td align="center"><img src="docs/screenshots/gui-profiles.png" width="280" alt="GUI command profiles tab"><br><sub><b>GUI</b> · Command profiles</sub></td>
    <td align="center"><img src="docs/screenshots/tui-diagnose.png" width="280" alt="Diagnose results"><br><sub><b>Diagnose</b> · scan results, drive checks</sub></td>
  </tr>
</table>

> The console screenshots were taken with the tool's own **PrtSc / F12** screenshot feature.

---

## ✨ What it does

Press **Ctrl+Alt+F8** to open the recovery console. The normal login console (**Ctrl+Alt+F3**) always stays available.

| Feature | Description |
|---|---|
| 🔍 **Diagnose** | Read-only scan for common login-loop causes. Writes a dated log when the log folder is available; the scan still runs when it is not. |
| 💽 **Chkdsk** | Scans one drive after a *Yes*. A second *Yes* appears **only** if errors were found, and that is the only path that can repair. Diagnose's own chkdsk line never repairs. |
| 📖 **Command list** | Ready-made fix commands with explanations and a risk colour. Nothing is ever run for you. |
| 📁 **Files** | Browse drives, copy, cut, paste and delete. `Enter` on a `.sh` file asks first, then marks it executable and runs it. |
| 🗒️ **Log & Screenshot** | Lists saved logs and screenshots. Optional *Log every move* (off by default, no password needed). |
| 🖼️ **Screenshots** | **PrtSc** (or **F12** if PrtSc sends nothing on the console) saves the screen as a small HTML page, named by date and time. |
| 🧰 **Reserve space** | A pre-allocated `.llr-reserve` file you can release when the disk is full, so the display manager can write again. |
| 🖥️ **GUI settings** | Appearance (themes, dark mode), reserve space, offline backup, log folder, command profiles. |

### 🔒 Safety by design

- Nothing runs on its own — every action waits for **Enter**, and anything that changes the system asks for the **admin password**.
- The password is checked directly through **PAM**, so a `NOPASSWD` sudoers rule cannot skip it.
- Command profiles are only *typed* into the recovery shell; they never run by themselves.

---

## 🧰 Reserve space

- A pre-allocated file (`.llr-reserve`) on `/`, and on `/home` too if it is a separate mount.
- Minimum **100 MB**. You choose the maximum in the GUI (*Reserve space* tab).
- If free space is short, 10% of the free space is kept free and the rest is reserved.
- **Back to lock screen** switches to the login screen (Ctrl+Alt+F7). Free space from **Command list → Reserve & internal tool log → Release the reserve space**.

## 🗒️ Logs and screenshots

- The log folder is chosen in the GUI (*Log & Screenshot* tab). The default is the Offline backup folder.
- If that drive is not connected, the box says *"log directory is not available"* and the log view stays empty.
- Screenshots are saved in the `screenshot` folder inside the log folder.

---

## 🚀 Install

**Easiest:** download `login-loop-recovery_<version>_all.deb` from the [Releases](../../releases) page and install it:

```bash
sudo apt install ./login-loop-recovery_<version>_all.deb
```

**From source:**

```bash
sudo ./llr-setup            # add --no-grub to skip the GRUB entry
llr-gui                     # settings GUI (needs PySide6)
```

---

## ⚠️ Not tested

GRUB entry, systemd services, polkit/pkexec, the GUI, and real login loops on real distros.
Only headless checks were run: PAM check, reserve logic, TUI menus, Files browsing, command runner.

Not run at all since 0.3.0: the Log tab, TUI Log, Chkdsk scan/repair, running `.sh` files, and the merge of these into 0.2.1.
Headless-checked only (0.3.8): the screenshot save, the Log & Screenshot lists, About.

## 📝 Changelog

- **0.3.14** — Log & Screenshot is back in the main menu (after Shell); the app icon has a wrench and gear on a calm blue-green background.
- **0.3.13** — Main menu reordered (System info, Back to lock screen, Restart console). Reserve and log actions moved into the Command Book; Settings trimmed to advanced mode, theme, key-hint bar, box alignment and font size. System info shows a Debian or Arch ASCII logo. Default theme is Mono; "ok" text in the Light theme is magenta. "Log in as normal" removed.
- **0.3.12** — Added the Diagnose screenshot; the `.deb` is published under GitHub Releases.
- **0.3.11** — README rewritten with screenshots (`docs/screenshots/`).
- **0.3.10** — Fixed the GUI tab showing `Log _Screenshot` (Qt treats a single `&` as a shortcut marker; now written as `&&`).
- **0.3.9** — "Log & SS" renamed to "Log & Screenshot" (TUI and GUI); Dark mode checkbox in GUI Appearance.
- **0.3.8** — PrtSc/F12 screenshots, Log & Screenshot, Help → About.
- **0.3.7** — Every TUI screen is one bordered box; Align moves the whole box.
