from otprunner.otpauth import Account
from otprunner.store import secretservice
from otprunner.store.secretservice import SecretServiceStore

GH = Account(secret=b"12345678901234567890", name="alice", issuer="GitHub")
NEW = "/org/freedesktop/secrets/collection/Default_5fkeyring"


class FakeSecretService:
    """A Secret Service with no default keyring yet, like GNOME after an automatic login."""

    def __init__(self):
        self.calls, self.items = [], {}

    async def call(self, bus, dest, path, iface, member, sig="", body=None):
        self.calls.append(member)
        if member == "CreateCollection":
            assert body[1] == "default"
            return ["/", "/prompt/1"]  # the user has to choose a password first
        if member == "SearchItems":
            return [list(self.items)]
        if member == "CreateItem":
            self.items[f"{path}/1"] = body[1][2].decode()
            return [f"{path}/1", "/"]
        raise AssertionError(member)

    async def get_prop(self, bus, dest, path, iface, prop):
        assert prop == "Locked"
        return False


def make(monkeypatch):
    fake = FakeSecretService()
    monkeypatch.setattr(secretservice, "call", fake.call)
    monkeypatch.setattr(secretservice, "get_prop", fake.get_prop)
    s = SecretServiceStore(None, "otprunner", False)  # collection "/": no default keyring

    async def prompt(path):
        fake.calls.append(f"prompt {path}")
        return None if path == "/" else NEW

    s._prompt = prompt
    return s, fake


async def test_reading_without_a_keyring_creates_nothing(monkeypatch):
    s, fake = make(monkeypatch)
    assert await s.names() == [] and await s.delete("x") is False
    assert fake.calls == []


async def test_first_write_creates_the_default_keyring(monkeypatch):
    s, fake = make(monkeypatch)
    await s.put("GitHub:alice", GH)
    assert fake.calls[:3] == ["CreateCollection", "prompt /prompt/1", "CreateItem"]
    assert s.collection == NEW and list(fake.items) == [f"{NEW}/1"]
