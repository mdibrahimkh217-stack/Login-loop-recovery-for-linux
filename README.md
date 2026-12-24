# Login Loop Recovery

Recovery console for login loops (for example when the disk is full), for Linux with a display manager.
Press Ctrl+Alt+F8 for the console. The real TTY (Ctrl+Alt+F3) always stays available.

- Nothing runs on its own. Every action needs Enter, and changes need the admin password.
- The admin password is checked directly through PAM, so a NOPASSWD sudoers rule cannot skip it.
- Log & Screenshot tab (GUI): folder for logs, default is the Offline backup folder. If that drive is not connected the box says "log directory is not available" and the log view stays empty. "Log every move" is off by default and does not ask for a password.
- TUI Log & Screenshot lists those files and the screenshots. Diagnose writes a dated log when the folder is available; the scan still runs when it is not.
- TUI Chkdsk scans one drive after Yes. A second Yes appears only when the scan found errors, and that is the only path that can repair. Diagnose's own chkdsk line never repairs.
- PrtSc (or F12 if PrtSc sends nothing on the console) saves the screen as a small HTML page in the `screenshot` folder inside the log folder, named by date and time. A short message shows in the bottom-right corner. Help > About describes it.
- In Files, Enter on a .sh file asks, then marks it executable and runs it.
- Reserve: a pre-allocated file (`.llr-reserve`) on `/` (and on `/home` if it is a separate mount).
  Minimum 100 MB. You choose the maximum in the GUI (Reserve tab). If free space is short,
  10% of the free space is kept free and the rest is reserved.
- Settings > "Log in as normal" frees the reserve so the display manager can write again.
  Then press Ctrl+Alt+F7 and log in, and free more space.

Install (root): `./llr-setup` (add `--no-grub` to skip the GRUB entry). GUI: `llr-gui` (needs PySide6).

## Not tested
GRUB entry, systemd services, polkit/pkexec, the GUI, and real login loops on real distros.
Only headless checks were run: PAM check, reserve logic, TUI menus, Files browsing, command runner.
New in 0.3.0 and not run at all: the Log tab, TUI Log, Chkdsk scan/repair, running .sh files, and the merge of these into 0.2.1.
New in 0.3.7: every TUI screen is one bordered box; Align moves the whole box. New in 0.3.8: PrtSc/F12 screenshots, Log & Screenshot, Help > About. Headless-checked only: the screenshot save, the Log & Screenshot lists, About.

New in 0.3.9: "Log & SS" renamed to "Log & Screenshot" (TUI and GUI); GUI Appearance has a Dark mode checkbox (applies at once, saved with Save appearance and options).
Changed in 0.3.14: Log & Screenshot is back in the main menu (after Shell). Changed in 0.3.13: the console main menu was reordered (System info added, Back to lock screen and Restart console); reserve and log actions moved into the Command Book; Settings trimmed; default theme is Mono; a calm app icon was added. Fixed in 0.3.10: the GUI tab showed "Log _Screenshot" because Qt treats a single & as a shortcut marker; it is now written as && so the tab reads "Log & Screenshot".
