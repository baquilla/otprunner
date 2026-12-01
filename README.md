<p align="center">
  <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/src/otprunner/data/otprunner.svg" width="96" alt="">
</p>

<h1 align="center">OTPRunner</h1>

<p align="center">
  <b>Your two-factor codes, one keystroke away.</b><br>
  TOTP codes in KRunner, with the secrets kept in your system keystore.
</p>

<p align="center">
  <a href="https://pypi.org/project/otprunner/"><img src="https://img.shields.io/pypi/v/otprunner" alt="PyPI"></a>
  <a href="https://github.com/baquilla/otprunner/actions/workflows/ci.yml"><img src="https://github.com/baquilla/otprunner/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/baquilla/otprunner/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="License: GPL-3.0-or-later"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/krunner-filter.png" width="463" alt="KRunner with the GitHub account selected: its code and a Copy button whose tooltip says Shift+Return">
</p>

Press <kbd>Alt</kbd>+<kbd>Space</kbd>, type `otp git`, press <kbd>Enter</kbd>: the code is typed
into the window you were in. <kbd>Shift</kbd>+<kbd>Enter</kbd> copies it instead. No phone to
unlock, no app window to open, and only the line you select shows its code.

## Why OTPRunner

- **Fast.** Codes live where you already search. Type a few letters, press Enter, done.
- **Safe storage.** Secrets go to the keystore your desktop already has: KWallet on KDE, or
  the Secret Service (GNOME Keyring, KeePassXC). Never in plain files.
- **No terminal needed.** Add an account straight from KRunner by selecting the QR code on
  screen, pasting it, or showing it to the webcam.
- **Portable.** Import and export standard `otpauth://` links and Google Authenticator
  transfer codes, including QR codes to move your accounts to your phone.
- **A full CLI too.** Everything the runner does also works from the terminal.

## A quick tour

| | |
|---|---|
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/krunner-commands.png" width="400" alt="otp on its own lists the commands"> | **`otp`** on its own shows what you can do. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/krunner-add.png" width="400" alt="otp add offers clipboard, screen and camera"> | **`otp add`** reads a QR code from the screen, the clipboard or the camera. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/krunner-prefix.png" width="400" alt="otp re shows a matching account, then rename and remove"> | **`otp re`** shows the matching accounts, then the commands that start with what you typed. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/krunner-more.png" width="400" alt="otp a with a '+9 more' line"> | Long lists are trimmed so the commands stay visible. Keep typing to narrow down. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/notification.png" width="260" alt="Notification: code for GitHub:alice copied"> | <kbd>Enter</kbd> types the current code where you were; <kbd>Shift</kbd>+<kbd>Enter</kbd> copies it. Typing works on X11 and on Plasma 6 with Wayland; elsewhere <kbd>Enter</kbd> copies. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/export-confirm.png" width="400" alt="Export confirmation dialog"> | **`otp export`** shows QR codes to scan with your phone, after a warning. |
| <img src="https://raw.githubusercontent.com/baquilla/otprunner/main/docs/img/export-qr.png" width="400" alt="Two Google Authenticator transfer QR codes side by side"> | All the codes in one window, sized to fit your screen. |

## Install

```bash
sudo apt install pipx        # Debian/Ubuntu; use your distribution's package otherwise
pipx install otprunner
pipx ensurepath              # puts ~/.local/bin in your PATH: then open a new terminal
otprunner install            # registers the KRunner plugin and the user service
otprunner doctor             # checks the keystore, clipboard, screen capture…
```

If `otprunner` is not found after `pipx ensurepath`, open a new terminal (or log in again):
on a new system, `~/.local/bin` is only added to the `PATH` of terminals opened afterwards.

Then open KRunner and type `otp add`.

It is used daily on Plasma 5.27 with X11, and tested from a clean install on Kubuntu 26.04
(Plasma 6.6) and 26.10 (Plasma 6.7) with Wayland; it also installs cleanly on Ubuntu 24.04
and 25.10. On GNOME (Ubuntu 26.04) the command line and GNOME Keyring work; search
integration is on the roadmap. Reports are welcome.

`otprunner uninstall` removes the plugin; your secrets stay in the keystore.

## Learn more

- [Usage](https://github.com/baquilla/otprunner/blob/main/docs/usage.md): every KRunner command, the CLI, configuration and system tools.
- [Design](https://github.com/baquilla/otprunner/blob/main/docs/design.md): how it works, how accounts are named and stored, security notes.
- [Contributing](https://github.com/baquilla/otprunner/blob/main/CONTRIBUTING.md): development, tests and translations.
- [Changelog](https://github.com/baquilla/otprunner/blob/main/CHANGELOG.md)

The interface is available in English and Spanish; new translations are welcome.

## Roadmap

Ideas and planned work; discussion and help welcome in the
[issues](https://github.com/baquilla/otprunner/issues).

- [x] **KDE Store**: a [showcase entry](https://www.opendesktop.org/p/2382645/), so
  OTPRunner can be found from KRunner's settings (*Get New Plugins*), in Plasma 5 and 6
  (KRunner uses the same store categories in both). It installs nothing: its *Install*
  button opens a terminal with the pipx instructions
  ([packaging/kde-store](https://github.com/baquilla/otprunner/tree/main/packaging/kde-store)).
- [x] **Type the code** into the previous window instead of copying it, from KRunner.
  <kbd>Enter</kbd> types when it can, and a button copies (`on_select` changes it).
  - [x] X11, with `xdotool`.
  - [x] Plasma 6 on Wayland, through the Remote Desktop portal (asks for permission once).
- [ ] **YubiKey as an additional store.** Keep the keystore as the default, and use any
  YubiKey that is plugged in alongside it:
  - when adding an account, choose where it goes: keystore (default) or a YubiKey;
  - when searching, show the YubiKey's codes next to the keystore ones (touch-protected
    credentials ask for a touch);
  - secrets on a YubiKey cannot be read back, so those accounts cannot be exported.
- [x] **Plasma 6 and Wayland**, tested on Kubuntu 26.04 (Plasma 6.6): accounts read back
  from KWallet 6, the clipboard read with `wl-clipboard`, codes typed through KWin and the
  Remote Desktop portal, and KRunner 6's order of calls (Teardown before Run).
- [ ] **Flathub**, so it shows up in Discover.
- [ ] **GNOME Shell search provider**, so accounts show up in the GNOME search:
  - Enter copies the code (GNOME does not let other programs see or focus windows, so it
    cannot be typed safely); the commands stay in the command line;
  - GNOME Shell only reads search providers from system directories, so `otprunner install`
    will need `sudo` once for one small file (it will print the exact command).
- [ ] More translations.
- [x] Translate the remaining Spanish code comments to English.

## License

[GPL-3.0-or-later](https://github.com/baquilla/otprunner/blob/main/LICENSE). Forks are
welcome; contributions back to this project even more so.
