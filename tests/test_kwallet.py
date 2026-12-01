from otprunner.otpauth import Account
from otprunner.store.kwallet import KWalletStore

GH = Account(secret=b"12345678901234567890", name="alice", issuer="GitHub")


class FakeKWalletd6:
    """Answers like kwalletd6 6.24: readPasswordList finds nothing, readPassword works.

    With ``first_run``, the wallet does not exist yet: the first open shows the setup wizard,
    creates the wallet and still answers -1, like kwalletd6 does.
    """

    def __init__(self, first_run=False):
        self.entries = {}
        self.wallets = [] if first_run else ["kdewallet"]
        self.opens = 0

    async def __call__(self, member, sig="", body=None):
        body = body or []
        match member:
            case "isOpen":
                return [True]
            case "wallets":
                return [list(self.wallets)]
            case "open":
                self.opens += 1
                if not self.wallets:
                    self.wallets.append(body[0])  # the wizard created it…
                    return [-1]  # …but this open fails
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


def store(first_run=False):
    s = KWalletStore(None, "otprunner", False, "org.kde.kwalletd6", "/modules/kwalletd6")
    s.wallet = "kdewallet"
    s._call = FakeKWalletd6(first_run)
    return s


async def test_reads_back_what_it_writes():
    s = store()
    await s.put("GitHub:alice", GH)
    assert await s.names() == ["GitHub:alice"]
    assert (await s.get("GitHub:alice")).secret == GH.secret
    await s.rename("GitHub:alice", "gh")
    assert list(await s.all()) == ["gh"]
    assert await s.delete("gh") and await s.names() == []


async def test_first_run_wizard_then_works():
    s = store(first_run=True)
    await s.put("GitHub:alice", GH)  # the open that showed the wizard failed; it is retried
    assert await s.names() == ["GitHub:alice"] and s._call.opens == 2


async def test_wallet_name_without_any_wallet(monkeypatch):
    """kwalletd6 6.29 with no wallet: networkWallet fails, localWallet answers."""
    from otprunner.dbusutil import DBusCallError

    s = store()

    async def fake(member, sig="", body=None):
        if member == "networkWallet":
            raise DBusCallError("org.freedesktop.DBus.Error.Failed", "Failed to query default collection")
        if member == "localWallet":
            return ["kdewallet"]
        raise AssertionError(member)

    s._call = fake
    assert await s._wallet_name() == "kdewallet"

    async def nothing(member, sig="", body=None):
        raise DBusCallError("org.freedesktop.DBus.Error.Failed", "no")

    s._call = nothing
    assert await s._wallet_name() == "kdewallet"  # KWallet's default name
