import pytest

from otprunner import clipboard, config, keyboard, runner
from otprunner.otpauth import Account
from otprunner.store import MemoryStore

GH = Account(secret=b"12345678901234567890", name="alice", issuer="GitHub")


STACK = "_NET_CLIENT_LIST_STACKING(WINDOW): window id # 0x16, 0x2c, 0x37, 0x21, 0xb"
WINDOWS = {  # bottom to top: kate (22), minimized (44), other desktop (55), panel (33), KRunner (11)
    "0x16": 'WM_CLASS(STRING) = "kate", "kate"\n_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_NORMAL\n'
    "_NET_WM_DESKTOP(CARDINAL) = 0\n_NET_WM_PID(CARDINAL) = 4242",
    "0x2c": 'WM_CLASS(STRING) = "dolphin", "dolphin"\n_NET_WM_STATE(ATOM) = _NET_WM_STATE_HIDDEN\n'
    "_NET_WM_DESKTOP(CARDINAL) = 0",
    "0x37": 'WM_CLASS(STRING) = "konsole", "konsole"\n_NET_WM_DESKTOP(CARDINAL) = 1',
    "0x21": 'WM_CLASS(STRING) = "plasmashell", "plasmashell"\n_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_DOCK',
    "0xb": 'WM_CLASS(STRING) = "krunner", "krunner"\n_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_NORMAL',
}


@pytest.fixture
def x11(monkeypatch, tmp_path):
    """An X11 session with fake xdotool and xprop; returns the log of xdotool calls.

    KRunner (11) has the focus for the first ``getactivewindow``; then the window written
    in ``tmp_path/active`` (22 by default). ``windowactivate`` changes it unless
    ``tmp_path/stuck`` exists.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log, active, first = tmp_path / "calls", tmp_path / "active", tmp_path / "first"
    active.write_text("22\n")
    (bin_dir / "xdotool").write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> {log}\n'
        'case "$1" in\n'
        "  search) echo 11 ;;\n"
        f"  getactivewindow) if [ -e {first} ]; then cat {active}; else touch {first}; echo 11; fi ;;\n"
        f'  windowactivate) [ -e {tmp_path}/stuck ] || echo "$3" > {active} ;;\n'
        "esac\n"
    )
    cases = "".join(f"  {wid}) cat <<'X'\n{props}\nX\n  ;;\n" for wid, props in WINDOWS.items())
    (bin_dir / "xprop").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = -root ]; then echo "{STACK}"; echo "_NET_CURRENT_DESKTOP(CARDINAL) = 0"; exit 0; fi\n'
        f'case "$2" in\n{cases}esac\n'
    )
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    return log


# TODO: these tests reach into Runner internals (_target, _last_match, _enter_action) and
# duplicate test_runner.make; a public way to await the target window, an injectable clock
# and a shared runner fixture in conftest.py would make them independent of the internals.
def make(on_select="copy"):
    s = MemoryStore()
    s.data = {"GitHub:alice": GH.to_uri()}

    async def factory():
        return s

    return runner.Runner(config.Config(on_select=on_select), factory)


async def test_target_is_the_window_under_krunner(x11):
    assert keyboard.method() == "xdotool"
    assert await keyboard.target_window() == "22:4242"  # not KRunner, the panel, minimized, other desktop


async def test_type_waits_for_krunner_to_close(x11):
    assert await keyboard.type_text("123456", "22:4242") == "xdotool"
    calls = x11.read_text().splitlines()
    assert calls[:3] == ["search --classname krunner", "getactivewindow", "getactivewindow"]
    assert calls[-1] == "type --clearmodifiers --delay 12 -- 123456"


async def test_type_brings_back_the_target(x11, tmp_path):
    (tmp_path / "active").write_text("66\n")  # KWin focused another window
    await keyboard.type_text("123456", "22:4242")
    calls = x11.read_text().splitlines()
    assert "windowactivate --sync 22" in calls and calls[-1].startswith("type ")


async def test_reused_window_id_is_not_typed_into(x11):
    # 22 now belongs to another process: the target window was closed and its id reused
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("123456", "22:999")
    assert not any(c.startswith("type ") for c in x11.read_text().splitlines()) if x11.exists() else True


async def test_never_types_into_another_window(x11, tmp_path):
    (tmp_path / "active").write_text("66\n")
    (tmp_path / "stuck").touch()
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("123456", "22:4242", wait=0.2)
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("123456", None)
    assert not any(c.startswith("type ") for c in x11.read_text().splitlines())


def test_no_typing_on_wayland(x11, monkeypatch):
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    assert keyboard.method() is None
    assert "Wayland" in keyboard.install_hint()


async def test_run_type_action_types_the_current_code(x11, monkeypatch):
    async def no_copy(*a, **k):
        raise AssertionError("typed codes are not copied")

    monkeypatch.setattr(clipboard, "copy", no_copy)
    r = make()
    await r.match("otp git")  # KRunner opens: the target window is looked up
    await r.run(f"code{runner.SEP}GitHub:alice", "type")
    assert x11.read_text().splitlines()[-1].endswith(f"-- {GH.code()}")
    r.end_session()
    assert r._target is not None  # Plasma 6 calls Teardown before Run: the target is kept…
    await r.run(f"code{runner.SEP}GitHub:alice", "type")
    assert x11.read_text().count("type --clearmodifiers") == 2
    await r.match("otp git")  # …and looked up again when KRunner opens next time
    assert await r._target == "22:4242"


async def test_old_target_is_not_used(x11, monkeypatch):
    copied = []

    async def fake_copy(text, bus=None):
        copied.append(text)
        return "fake"

    monkeypatch.setattr(clipboard, "copy", fake_copy)
    r = make("type")
    await r.match("otp git")
    await r._target
    r._last_match -= runner.TARGET_TTL + 1  # Run long after the last query
    await r.run(f"code{runner.SEP}GitHub:alice", "")
    assert copied and (not x11.exists() or "type --clearmodifiers" not in x11.read_text())


async def test_type_falls_back_to_copy(monkeypatch):
    copied = []

    async def failing(text, target, bus=None, wait=2.0):
        raise keyboard.KeyboardError("no luck")

    async def fake_copy(text, bus=None):
        copied.append(text)
        return "fake"

    monkeypatch.setattr(keyboard, "type_text", failing)
    monkeypatch.setattr(clipboard, "copy", fake_copy)
    await make("type").run(f"code{runner.SEP}GitHub:alice", "")  # Enter, on_select = type
    assert copied == [GH.code()]


async def test_code_buttons_follow_on_select(x11):
    for on_select, buttons in (("copy", ["type"]), ("type", ["copy"])):
        r = make(on_select)
        (m,) = await r.match("otp git")
        assert m[5]["actions"] == buttons
        assert await r._target == "22:4242"  # looked up in the background when KRunner opens


async def test_no_type_button_without_a_method(monkeypatch):
    monkeypatch.setattr(keyboard, "method", lambda: None)
    (m,) = await make().match("otp git")
    assert m[5]["actions"] == []


def test_dbus_props_hide_buttons_unless_given():
    props = runner._props({"subtext": "x"})
    assert props["actions"].signature == "as" and props["actions"].value == []
    assert runner._props({"actions": ["copy"]})["actions"].value == ["copy"]


def test_config_on_select(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('on_select = "type"')
    assert config.load(p).on_select == "type"
    p.write_text('on_select = "paste"')
    assert config.load(p).on_select == "auto"


async def test_auto_types_when_it_can(x11, monkeypatch):
    r = make("auto")
    (m,) = await r.match("otp git")
    assert r._enter_action() == "type" and m[5]["actions"] == ["copy"]
    await r._target
    monkeypatch.setattr(keyboard, "method", lambda: None)  # Wayland, no xdotool…
    (m,) = await r.match("otp git")
    assert r._enter_action() == "copy" and m[5]["actions"] == []


# --- Plasma 6 on Wayland -----------------------------------------------------------------
@pytest.fixture
def plasma6(monkeypatch, tmp_path):
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("KDE_SESSION_VERSION", "6")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def test_method_on_wayland(plasma6, monkeypatch):
    assert keyboard.method() == "portal"
    monkeypatch.setenv("KDE_SESSION_VERSION", "5")
    assert keyboard.method() is None and "Plasma 6" in keyboard.install_hint()


def test_keysyms():
    assert [keyboard.keysym(c) for c in "09a\n"] == [0x30, 0x39, 0x61, 0xFF0D]
    assert keyboard.keysym("ñ") == 0xF1 and keyboard.keysym("€") == 0x1000000 | 0x20AC


class FakePortal:
    """Records the portal calls; Start answers ``start_code``."""

    def __init__(self, monkeypatch, start_code=0, active=("22", False)):
        self.calls, self.keys, self.start_code, self.active = [], [], start_code, active
        monkeypatch.setattr(keyboard.portal, "request", self.request)
        monkeypatch.setattr(keyboard, "call", self.call)
        monkeypatch.setattr(keyboard.kwin, "active_window", self.active_window)
        monkeypatch.setattr(keyboard.kwin, "activate", self.activate)

    async def request(self, bus, iface, member, sig, args, options, timeout):
        self.calls.append((member, {k: v.value for k, v in options.items()}))
        if member == "CreateSession":
            return 0, {"session_handle": keyboard.Variant("o", "/session/1")}
        if member == "Start":
            return self.start_code, {"restore_token": keyboard.Variant("s", "tok-2")}
        return 0, {}

    async def call(self, bus, dest, path, iface, member, sig="", body=None):
        if member == "NotifyKeyboardKeysym":
            self.keys.append((body[2], body[3]))
        else:
            self.calls.append((member, path))
        return []

    async def active_window(self, bus):
        return self.active

    async def activate(self, bus, window):
        self.calls.append(("activate", window))
        return window == "22"


async def test_portal_types_and_keeps_the_permission(plasma6, monkeypatch):
    keyboard._save_token("tok-1")
    fake = FakePortal(monkeypatch)
    assert await keyboard.type_text("12", "22", bus=object()) == "portal"
    select = dict(fake.calls)["SelectDevices"]
    assert select == {"types": 1, "persist_mode": 2, "restore_token": "tok-1"}
    assert fake.keys == [(0x31, 1), (0x31, 0), (0x32, 1), (0x32, 0)]
    assert ("Close", "/session/1") in fake.calls
    assert keyboard.token_path().read_text() == "tok-2" and oct(keyboard.token_path().stat().st_mode)[-3:] == "600"


async def test_portal_brings_back_the_target(plasma6, monkeypatch):
    fake = FakePortal(monkeypatch, active=("66", False))  # another window got the focus
    await keyboard.type_text("1", "22", bus=object())
    assert ("activate", "22") in fake.calls and fake.keys


async def test_portal_never_types_elsewhere(plasma6, monkeypatch):
    fake = FakePortal(monkeypatch, active=("66", False))
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("1", "99", bus=object())  # 99 cannot be activated
    assert fake.keys == [] and ("Close", "/session/1") in fake.calls


async def test_portal_permission_refused(plasma6, monkeypatch):
    fake = FakePortal(monkeypatch, start_code=1)
    with pytest.raises(keyboard.KeyboardError, match="permission"):
        await keyboard.type_text("1", "22", bus=object())
    assert fake.keys == [] and not keyboard.token_path().exists()
