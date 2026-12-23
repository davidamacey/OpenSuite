"""No passphrase, token, search text or producer text in the logs or on the screen."""

from __future__ import annotations

import logging
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from argon2 import PasswordHasher
from limits.aio.storage import MemoryStorage
from redis.asyncio import Redis
from test_ask_service import Server, chunk, reader_with_a_line
from test_fusion import FakeAdapter, MemoryRedis, search_service, settings

from opensuite.portal.ask.service import Ask, AskGate
from opensuite.portal.auth import Session
from opensuite.portal.auth.limits import LoginLimits
from opensuite.portal.auth.sessions import RedisSessions
from opensuite.portal.producers.base import ProducerUnavailable
from opensuite.portal.schemas import AskIn, SearchParams
from scripts import set_passphrase

PASSPHRASE = "correct horse battery"
QUESTION = "where-did-grandma-hide-the-key"
SECRET = "session-secret-value"


def cheap_hasher() -> PasswordHasher:
    return PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


async def test_a_sign_in_a_search_and_a_question_log_nothing_private(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    config = settings(
        session_secret=SECRET,
        household_passphrase_argon2=cheap_hasher().hash(PASSPHRASE),
        llm_api_key="llm-key-value",
    )
    sessions = RedisSessions(cast(Redis, MemoryRedis()), config)
    limits = LoginLimits(MemoryStorage())
    server = Server(chunk(content="The answer [1]."))
    reader = reader_with_a_line()
    broken = FakeAdapter("openaudio", error=ProducerUnavailable(QUESTION))
    search = search_service(reader, broken)
    ask = Ask(search, reader, server.client(llm_api_key="llm-key-value"), AskGate(2), config)

    for _ in range(6):
        await limits.hit("visitor")
    refused = await sessions.login("not the passphrase")
    session = await sessions.login(PASSPHRASE)
    assert session
    await sessions.verify(session.token)
    await search.search(SearchParams(q=QUESTION), host="nas.test")
    answered = [e async for e in ask.answer(AskIn(q=QUESTION), host="nas.test")]

    assert (refused, answered[-1].type) == (None, "done")
    assert "live search of openaudio" in caplog.text
    private = (
        PASSPHRASE,
        "not the passphrase",
        QUESTION,
        SECRET,
        session.token,
        "llm-key-value",
        "the kettle",
        "The answer",
    )
    assert [word for word in private if word in caplog.text] == []


def test_a_session_does_not_print_its_token() -> None:
    assert "secret-token" not in repr(Session("secret-token", datetime.now(UTC)))


def run_script(monkeypatch: pytest.MonkeyPatch, target: Path, first: str, second: str) -> int:
    typed = iter([first, second])
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": next(typed))
    monkeypatch.setattr(sys, "argv", ["set_passphrase.py", "--file", str(target)])
    return set_passphrase.main()


def test_the_script_writes_a_private_hash_and_never_the_passphrase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "secrets" / "household_passphrase_argon2"

    done = run_script(monkeypatch, target, PASSPHRASE, PASSPHRASE)

    stored = target.read_text(encoding="utf-8").strip()
    assert done == 0
    assert PasswordHasher().verify(stored, PASSPHRASE)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    out = capsys.readouterr()
    assert PASSPHRASE not in out.out + out.err + stored


@pytest.mark.parametrize(("first", "second"), [(PASSPHRASE, "something else"), ("short", "short")])
def test_the_script_refuses_a_mismatch_or_a_short_passphrase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, first: str, second: str
) -> None:
    target = tmp_path / "hash"

    assert run_script(monkeypatch, target, first, second) == 1
    assert not target.exists()
