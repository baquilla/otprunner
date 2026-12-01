from otprunner.otpauth import Account
from otprunner.store.kwallet import KWalletStore

GH = Account(secret=b"12345678901234567890", name="alice", issuer="GitHub")


class FakeKWalletd6:
    """Answers like kwalletd6 6.24: readPasswordList finds nothing, readPassword works."""

    def __init__(self):
        self.entries = {}

    async def __call__(self, member, sig="", body=None):
        body = body or []
        match member:
            case "isOpen":
                return [True]
            case "open":
                return [7]
            case "hasFolder":
                return [True]
            case "entryList":
                return [list(self.entries)]
            case "readPassword":
                return [self.entries.get(body[2], "")]
            case "readPasswordList":
                return [{}]
            case "writePassword":
                self.entries[body[2]] = body[3]
                return [0]
            case "hasEntry":
                return [body[2] in self.entries]
            case "removeEntry":
                del self.entries[body[2]]
                return [0]
        raise AssertionError(member)


def store():
    s = KWalletStore(None, "otprunner", False, "org.kde.kwalletd6", "/modules/kwalletd6")
    s._call = FakeKWalletd6()
    return s


async def test_reads_back_what_it_writes():
    s = store()
    await s.put("GitHub:alice", GH)
    assert await s.names() == ["GitHub:alice"]
    assert (await s.get("GitHub:alice")).secret == GH.secret
    await s.rename("GitHub:alice", "gh")
    assert list(await s.all()) == ["gh"]
    assert await s.delete("gh") and await s.names() == []
