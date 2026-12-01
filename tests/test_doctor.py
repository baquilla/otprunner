from otprunner import doctor
from otprunner.doctor import GREEN, ORANGE, RED
from otprunner.session import Session as Context

DBUS_NAMES = ("org.kde.KWin", "org.kde.krunner", "org.kde.klipper", "org.freedesktop.portal.Desktop")
ALL_DBUS = dict.fromkeys((*DBUS_NAMES, "org.freedesktop.Notifications"), True)


def sections(ctx, bins=(), dbus=None, devices=(), readers=()):
    secs = doctor.tool_sections(ctx, lambda b: b in bins, dbus or ALL_DBUS, list(devices), list(readers))
    return {s.title.split(" (")[0]: s for s in secs}


def names(sec):
    return [n.strip() for _ok, n, _note in sec.items]


def test_kde_x11_shows_only_what_applies():
    s = sections(Context(wayland=False, kde=True), bins={"xclip", "xdotool", "xprop", "spectacle", "kdialog"})
    assert names(s["Clipboard"]) == ["Klipper (DBus)", "xclip", "xsel"]  # no wl-clipboard
    assert names(s["Screen capture"]) == ["spectacle", "XDG Screenshot portal"]  # no gnome-screenshot, maim
    assert names(s["Dialogs"]) == ["kdialog"]
    assert all(sec.status == GREEN for sec in s.values()), {k: v.status for k, v in s.items()}


def test_kde_wayland_without_wl_clipboard_is_orange():
    s = sections(Context(wayland=True, kde=True), bins={"spectacle", "kdialog"})
    clip = s["Clipboard"]
    assert names(clip) == ["Klipper (DBus)", "wl-clipboard"]
    assert clip.status == ORANGE and "wl-clipboard" in clip.hints[0]
    assert s["Typing codes"].status == GREEN and s["Typing codes"].items[0][0] is None  # Plasma 5: info only
    s = sections(Context(wayland=True, kde=True, plasma6=True), bins={"wl-copy", "wl-paste"})
    assert s["Typing codes"].items[0][:2] == (True, "KWin + Remote Desktop portal")


def test_gnome_shows_nothing_from_kde():
    dbus = {**ALL_DBUS, "org.kde.krunner": False, "org.kde.klipper": False}
    s = sections(Context(wayland=False, kde=False), bins={"xclip", "zenity", "gnome-screenshot"}, dbus=dbus)
    assert "KRunner" not in s
    assert names(s["Clipboard"]) == ["xclip", "xsel"]
    assert names(s["Dialogs"]) == ["zenity"]
    assert "spectacle" not in names(s["Screen capture"])


def test_red_when_nothing_works():
    dbus = dict.fromkeys(ALL_DBUS, False)
    s = sections(Context(wayland=False, kde=True), dbus=dbus)
    assert s["KRunner"].status == RED and s["Clipboard"].status == RED and s["Dialogs"].status == RED
    assert s["Notifications"].status == ORANGE and s["Typing codes"].status == ORANGE


def test_options_without_any_working():
    sec = doctor.Section("X")
    sec.options([("a", False)], RED, "install a")
    assert sec.status == RED and sec.hints == ["install a"] and sec.in_use is None


def test_camera_only_matters_with_a_camera():
    ctx = Context(wayland=False, kde=True)
    assert sections(ctx)["Camera"].status == GREEN
    assert sections(ctx, devices=["/dev/video0"])["Camera"].status == ORANGE
    assert sections(ctx, devices=["/dev/video0"], readers=["zbarcam"])["Camera"].status == GREEN


def test_unknown_context_shows_everything():
    s = sections(Context(wayland=None, kde=None))
    assert names(s["Clipboard"]) == ["Klipper (DBus)", "wl-clipboard", "xclip", "xsel"]
    assert "KRunner" in s and s["Typing codes"].status == GREEN


def test_render_marks_the_option_in_use():
    sec = doctor.Section("X")
    sec.options([("a", False), ("b", True)], RED, "never shown: b works")
    sec.worse(ORANGE, "do something")
    assert sec.render() == ["🟠 X", "     ✘ a", "     ✔ b  ← in use", "     ! do something"]


def test_session_detect(monkeypatch):
    from otprunner import session

    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("KDE_SESSION_VERSION", "5")
    assert session.detect() == Context(wayland=False, kde=True)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("KDE_SESSION_VERSION", "6")
    assert session.detect() == Context(wayland=True, kde=True, plasma6=True)
    monkeypatch.setenv("XDG_SESSION_TYPE", "tty")
    for var in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP"):
        monkeypatch.delenv(var, raising=False)
    assert not session.detect().known
