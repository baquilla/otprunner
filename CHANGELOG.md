# Changelog

## Unreleased

- KWallet: the first use on a new account works: KWallet's setup wizard answered the first
  request with a failure even after creating the wallet; OTPRunner now opens it again.
- `install`/`uninstall` only restart KRunner when its plugin list changes, and never while it
  is still starting: Plasma 6 KRunner could crash when asked to quit at that moment.
- `list` stays aligned with 8-digit codes.
- Install steps include `pipx ensurepath` (on a new system, `otprunner` was not found).
- `doctor`: each section starts with 🟢 (works), 🟠 (works, can be improved) or 🔴 (must be
  fixed), and a summary lists what to review. It only shows the options that apply to the
  session (X11 or Wayland, KDE or not), and the clipboard is a single section.
- KRunner: *Type the code* action, which types the code into the previous window instead of
  copying it: on X11 with `xdotool` and `xprop`, and on Plasma 6 with Wayland through KWin
  scripts and the Remote Desktop portal (which asks for permission the first time).
  - When typing is available it is what Enter does, and the button (Shift+Enter) copies;
    `on_select = "copy"` swaps them.
  - The window is the one under KRunner when it opened; if the focus cannot be brought back
    to it, nothing is typed: the code is copied and the notification says why.

## 0.2.2 (2026-12-01)

- KWallet 6: accounts were saved but not read back (`list` empty, no results in KRunner),
  because kwalletd6 returns nothing from `readPasswordList`. Entries are now read one by one.
- Clipboard: read the real clipboard (wl-paste, xclip, xsel) before Klipper, whose history
  skips text marked as secret by password managers and then gave an older entry.
- `doctor`, `install` and the “No otpauth code found” message say when wl-clipboard (Wayland)
  or xclip (X11) is missing.

## 0.2.1 (2026-11-25)

- Python 3.10: keep zxing-cpp below 3.2, which has no wheels for it and fails to build.
- KDE Store showcase entry (`packaging/kde-store/`, built with `scripts/kde-store.sh`): it
  installs nothing and explains how to install OTPRunner with pipx.

## 0.2.0 (2026-11-24)

First public release, rewritten from a personal script.

- Secrets in the system keystore: native KWallet on KDE, Secret Service elsewhere.
- KRunner: `otp` lists the commands; filters show matching accounts and the commands that
  start with the text; long lists are trimmed so the commands stay visible.
- Codes shown only on the selected line by default (`show_codes`).
- Add accounts from KRunner or the CLI: QR code on screen, clipboard (link or image), camera.
- Import and export `otpauth://` and Google Authenticator `otpauth-migration://`; a single
  account exports as `otpauth://`; several, as transfer codes shown together in one window.
- Links stored exactly as received; same secret replaces the link and keeps the name.
- CLI with the same commands as the runner; `doctor` diagnostics.
- DBus activation through a systemd user unit; idle exit.
- English and Spanish interface.
- Icon.
