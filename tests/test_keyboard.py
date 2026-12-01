import pytest

from otprunner import clipboard, config, keyboard, runner
from otprunner.otpauth import Account
from otprunner.store import MemoryStore

GH = Account(secret=b"12345678901234567890", name="alice", issuer="GitHub")


STACK = "_NET_CLIENT_LIST_STACKING(WINDOW): window id # 0x16, 0x2c, 0x37, 0x21, 0xb"
WINDOWS = {  # bottom to top: kate (22), minimized (44), other desktop (55), panel (33), KRunner (11)
    "0x16": 'WM_CLASS(STRING) = "kate", "kate"\n_NET_WM_WINDOW_TYPE(ATOM) = _NET_WM_WINDOW_TYPE_NORMAL\n'
    "_NET_WM_DESKTOP(CARDINAL) = 0",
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


def make(on_select="copy"):
    s = MemoryStore()
    s.data = {"GitHub:alice": GH.to_uri()}

    async def factory():
        return s

    return runner.Runner(config.Config(on_select=on_select), factory)


async def test_target_is_the_window_under_krunner(x11):
    assert keyboard.method() == "xdotool"
    assert await keyboard.target_window() == "22"  # not KRunner, the panel, minimized, other desktop


async def test_type_waits_for_krunner_to_close(x11):
    assert await keyboard.type_text("123456", "22") == "xdotool"
    calls = x11.read_text().splitlines()
    assert calls[:3] == ["search --classname krunner", "getactivewindow", "getactivewindow"]
    assert calls[-1] == "type --clearmodifiers --delay 12 -- 123456"


async def test_type_brings_back_the_target(x11, tmp_path):
    (tmp_path / "active").write_text("66\n")  # KWin focused another window
    await keyboard.type_text("123456", "22")
    calls = x11.read_text().splitlines()
    assert "windowactivate --sync 22" in calls and calls[-1].startswith("type ")


async def test_never_types_into_another_window(x11, tmp_path):
    (tmp_path / "active").write_text("66\n")
    (tmp_path / "stuck").touch()
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("123456", "22", wait=0.2)
    with pytest.raises(keyboard.KeyboardError):
        await keyboard.type_text("123456", None)
    assert not any(c.startswith("type ") for c in x11.read_text().splitlines())


def test_no_typing_on_wayland(x11, monkeypatch):
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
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
    assert r._target is None


async def test_type_falls_back_to_copy(monkeypatch):
    copied = []

    async def failing(text, target, wait=2.0):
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
        assert await r._target == "22"  # looked up in the background when KRunner opens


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
