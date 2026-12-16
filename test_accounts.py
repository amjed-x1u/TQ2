"""Sign-in accounts: the store (hashing, roles, lockout) and the app shell (gate, roles, sign out)."""
import os

import pytest
from streamlit.testing.v1 import AppTest

from qtrust import accounts, config
from qtrust.accounts import AccountError, AccountStore

APP = os.path.join(config.ROOT, "streamlit_app.py")
PW = "correct-horse-9"


@pytest.fixture()
def store():
    return AccountStore(":memory:")


# ---- store ----

def test_password_is_stored_only_as_a_salted_hash(store):
    store.create("amina", PW)
    stored = store._db.execute("SELECT pw_hash FROM accounts").fetchone()[0]
    assert PW not in stored and stored.startswith("pbkdf2_sha256$")
    assert accounts.hash_password(PW) != accounts.hash_password(PW)  # a new salt each time
    assert accounts.verify_password(PW, stored) and not accounts.verify_password(PW + "x", stored)


def test_sign_in_returns_the_role_and_ignores_name_case(store):
    store.create("Amina", PW)
    store.create("bank.ops", PW, role="admin")
    assert store.authenticate("AMINA", PW) == accounts.Account("amina", "customer")
    assert store.authenticate("bank.ops", PW).role == "admin"


def test_wrong_password_and_unknown_name_give_the_same_answer(store):
    store.create("amina", PW)
    for name, pw in (("amina", "wrong-password"), ("nobody", PW)):
        with pytest.raises(AccountError) as e:
            store.authenticate(name, pw)
        assert e.value.code == "bad_credentials"


@pytest.mark.parametrize("name,pw,code", [
    ("ab", PW, "bad_username"), ("has space", PW, "bad_username"), ("-dash-first", PW, "bad_username"),
    ("amina", "short", "weak_password"), ("amina", "x" * 129, "long_password"),
])
def test_bad_new_accounts_are_refused(store, name, pw, code):
    with pytest.raises(AccountError) as e:
        store.create(name, pw)
    assert e.value.code == code


def test_names_are_unique_and_roles_are_checked(store):
    store.create("amina", PW)
    with pytest.raises(AccountError) as e:
        store.create("AMINA", PW)
    assert e.value.code == "taken"
    with pytest.raises(AccountError) as e:
        store.create("root", PW, role="superuser")
    assert e.value.code == "bad_role"


def test_account_locks_after_repeated_wrong_passwords_then_unlocks(store):
    store.create("amina", PW)
    now = 1_000_000.0
    for _ in range(accounts.MAX_FAILURES - 1):
        with pytest.raises(AccountError):
            store.authenticate("amina", "wrong-password", now=now)
    with pytest.raises(AccountError) as e:
        store.authenticate("amina", "wrong-password", now=now)
    assert e.value.code == "locked"
    with pytest.raises(AccountError) as e:  # even the right password waits out the lock
        store.authenticate("amina", PW, now=now + 10)
    assert e.value.code == "locked"
    assert store.authenticate("amina", PW, now=now + accounts.LOCK_SECONDS + 1).username == "amina"


def test_command_line_creates_an_admin(tmp_path, monkeypatch):
    answers = iter([PW, PW])
    monkeypatch.setattr(accounts.getpass, "getpass", lambda prompt="": next(answers))
    db = str(tmp_path / "acc.sqlite")
    assert accounts.main(["add-admin", "bank.ops", "--db", db]) == 0
    assert AccountStore(db).authenticate("bank.ops", PW).role == "admin"


def test_command_line_refuses_two_different_passwords(tmp_path, monkeypatch):
    answers = iter([PW, PW + "x"])
    monkeypatch.setattr(accounts.getpass, "getpass", lambda prompt="": next(answers))
    db = str(tmp_path / "acc.sqlite")
    assert accounts.main(["add-admin", "bank.ops", "--db", db]) == 1
    assert AccountStore(db).count() == 0


# ---- app shell (sign-in switched on; it is off by default) ----

@pytest.fixture()
def signin_on(monkeypatch):
    monkeypatch.setattr(config, "SIGNIN_ENABLED", True)


def _shell(account=None, **state):
    at = AppTest.from_file(APP, default_timeout=180)
    if account:
        at.session_state["account"] = account
    for key, value in state.items():
        at.session_state[key] = value
    return at.run()


def _sidebar_text(at):
    return " ".join(m.value for m in at.sidebar.markdown) + " ".join(c.value for c in at.sidebar.caption)


def test_customer_sees_only_customer_pages_even_if_asking_for_admin(signin_on):
    at = _shell({"username": "amina", "role": "customer"}, view_mode="admin")
    assert not at.exception
    assert at.session_state["view_mode"] == "user"
    assert [b.key for b in at.button_group if b.key == "view_mode"] == []  # no view switch for customers
    assert "Signed in as amina (customer)" in _sidebar_text(at)
    assert any("st-key-cust_pay_card" in m.value for m in at.markdown)  # the customer view's styles


def test_admin_starts_in_the_admin_view(signin_on):
    at = _shell({"username": "bank.ops", "role": "admin"})
    assert not at.exception
    assert at.session_state["view_mode"] == "admin"
    assert "Signed in as bank.ops (bank admin)" in _sidebar_text(at)
    assert [b.key for b in at.button_group if b.key == "view_mode"] == ["view_mode"]  # admins can switch


def test_sign_out_returns_to_the_sign_in_screen(signin_on):
    at = _shell({"username": "bank.ops", "role": "admin"})
    at.button(key="signout").click().run()
    assert not at.exception
    assert "account" not in at.session_state
    assert any("Sign in to TQ2" in title.value for title in at.title)


def test_create_account_then_sign_in_from_the_screen(signin_on, tmp_path, monkeypatch):
    import ui.common as common
    store = AccountStore(str(tmp_path / "acc.sqlite"))
    monkeypatch.setattr(common, "get_accounts", lambda path=None: store)
    import ui.signin as signin
    monkeypatch.setattr(signin, "get_accounts", lambda path=None: store)

    at = _shell()
    at.text_input(key="signup_user").input("amina")
    at.text_input(key="signup_pw").input(PW)
    at.text_input(key="signup_pw2").input(PW)
    at.button[[b.label for b in at.button].index("Create account")].click().run()
    assert not at.exception
    assert at.session_state["account"] == {"username": "amina", "role": "customer"}
    assert store.authenticate("amina", PW).role == "customer"


def test_wrong_password_on_the_screen_shows_an_error(signin_on, tmp_path, monkeypatch):
    store = AccountStore(str(tmp_path / "acc.sqlite"))
    store.create("amina", PW)
    import ui.signin as signin
    monkeypatch.setattr(signin, "get_accounts", lambda path=None: store)
    at = _shell()
    at.text_input(key="signin_user").input("amina")
    at.text_input(key="signin_pw").input("wrong-password")
    at.button[[b.label for b in at.button].index("Sign in")].click().run()
    assert "account" not in at.session_state
    assert any("Wrong username or password" in e.value for e in at.error)
