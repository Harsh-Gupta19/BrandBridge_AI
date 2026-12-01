"""scripts/set_test_password.py: only @example.com accounts, typed phrase, hidden password."""

from contextlib import contextmanager

from app.core.security import verify_password
from app.models.enums import UserRole
from app.models.user import User
from scripts import set_test_password as script
from scripts._matching_eval import Deps
from tests.support.content_db import user


def _deps(db, *, phrase=script.PHRASE, tty=True, out=None):
    @contextmanager
    def session():
        yield db

    return Deps(session=session, input=lambda prompt: phrase, isatty=lambda: tty,
                out=(out or []).append, target=lambda: ("localhost", 5432, "/test"))


def _seed(db, email):
    row = user(db, UserRole.CREATOR)
    row.email = email
    db.commit()
    return row


def test_dry_run_changes_nothing_and_real_addresses_are_refused(content_db):
    row = _seed(content_db, "divya@example.com")
    before = row.hashed_password
    out = script.run(script.parser().parse_args(["--email", "Divya@example.com"]), _deps(content_db))
    assert out["dry_run"] is True and out["found"] == ["divya@example.com"]
    out = script.run(script.parser().parse_args(["--email", "someone@gmail.com", "--apply"]),
                     _deps(content_db))
    assert "refused" in out
    assert content_db.get(User, row.id).hashed_password == before


def test_apply_sets_the_password_after_the_phrase(content_db):
    row = _seed(content_db, "aathira@example.com")
    args = script.parser().parse_args(["--email", "aathira@example.com", "--apply"])
    wrong = script.run(args, _deps(content_db, phrase="no"), read_password=lambda _: "TestPass2026")
    assert "refused" in wrong
    short = script.run(args, _deps(content_db), read_password=lambda _: "short")
    assert "refused" in short
    out = script.run(args, _deps(content_db), read_password=lambda _: "TestPass2026")
    assert out["applied"] is True and out["updated"] == 1
    assert verify_password("TestPass2026", content_db.get(User, row.id).hashed_password)
    assert "TestPass2026" not in str(out)


def test_apply_needs_a_terminal(content_db):
    _seed(content_db, "param@example.com")
    args = script.parser().parse_args(["--email", "param@example.com", "--apply"])
    out = script.run(args, _deps(content_db, tty=False), read_password=lambda _: "TestPass2026")
    assert "refused" in out
