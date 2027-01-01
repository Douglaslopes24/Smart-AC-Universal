"""A fila de mensagens no banco: ordem, prazos, tentativas e o que acontece depois de uma queda."""

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.core.clock import utcnow
from backend.database.models import Notification, Recipient
from backend.notifications import outbox
from backend.notifications.outbox import Outbox, set_problem
from backend.notifications.policy import wants_of
from tests.test_behavior_api import store

pytestmark = pytest.mark.integration


@pytest.fixture
def box(app) -> Outbox:
    return Outbox(app.state.db, app.state.bus)


async def person(app, name: str, channel="telegram", address="1") -> Recipient:
    found = Recipient(name=name, channel=channel, address=address, since=utcnow())
    await store(app, found)
    return found


async def put(app, who: Recipient, key: str, kind="incident", **values) -> uuid.UUID | None:
    async with app.state.db.session() as session:
        return await outbox.put(session, wants_of(who), kind, key, title=key, happened_at=utcnow(), **values)


async def rows(app) -> dict[str, Notification]:
    async with app.state.db.session() as session:
        return {row.key: row for row in await session.scalars(select(Notification))}


async def test_the_same_thing_is_never_said_twice(app, box):
    ana, rui = await person(app, "Ana"), await person(app, "Rui", address="2")
    assert await put(app, ana, "a")
    assert await put(app, ana, "a") is None
    assert await put(app, rui, "a")


async def test_critical_first_one_at_a_time_and_videos_apart(app, box):
    ana, rui = await person(app, "Ana"), await person(app, "Rui", address="2")
    await put(app, ana, "antes", level="suspect")
    await put(app, ana, "grave", level="critical")
    await put(app, ana, "vídeo", "video", level="critical")
    await put(app, rui, "outro", level="info")
    await put(app, rui, "depois", level="critical", next_at=utcnow() + timedelta(seconds=60))
    await put(app, await person(app, "Zap", "whatsapp", "5511999990000"), "zap")
    taken = await box.take("telegram", videos=False, most=4, busy=set())
    assert [row.key for row in taken] == ["grave", "outro"]
    assert await box.take("telegram", videos=False, most=4, busy={ana.id, rui.id}) == []
    assert [row.key for row in await box.take("telegram", videos=True, most=1, busy=set())] == ["vídeo"]
    await box.change(taken[0], status="sent", sent_at=utcnow())
    assert [row.key for row in await box.take("telegram", videos=False, most=4, busy=set())] == ["antes"]
    assert await box.next_due("whatsapp") <= utcnow()


async def test_a_lost_delivery_returns_to_the_queue(app, box):
    await put(app, await person(app, "Ana"), "a")
    (row,) = await box.take("telegram", videos=False, most=1, busy=set())
    assert await box.take("telegram", videos=False, most=1, busy=set()) == []
    async with app.state.db.session() as session:
        await session.execute(update(Notification).values(lease_until=utcnow() - timedelta(seconds=1)))
    (again,) = await box.take("telegram", videos=False, most=1, busy=set())
    assert (again.id, again.attempts) == (row.id, 2)
    await box.recover()
    assert (await rows(app))["a"].status == "waiting"


async def test_waits_longer_after_each_failure_and_then_gives_up(app, box):
    await put(app, await person(app, "Ana"), "a")
    waits = []
    for _ in range(20):
        async with app.state.db.session() as session:
            await session.execute(update(Notification).values(next_at=utcnow()))
        (row,) = await box.take("telegram", videos=False, most=1, busy=set())
        await box.retry(row, "Não deu.")
        waits.append(((await rows(app))["a"].next_at - utcnow()).total_seconds())
    assert 4 < waits[0] < 7
    assert waits[1] > 9
    assert max(waits) <= 1800 * 1.3
    last = (await rows(app))["a"]
    assert (last.status, last.error, last.attempts) == ("failed", "Não deu.", 20)


async def test_what_is_too_old_or_has_no_channel_leaves_the_queue(app, box):
    ana, rui = await person(app, "Ana"), await person(app, "Rui", "whatsapp", "5511999990000")
    await put(app, ana, "velha", created_at=utcnow() - timedelta(hours=25))
    await put(app, ana, "nova")
    await put(app, rui, "zap")
    await box.give_up({"telegram"})
    found = {key: (row.status, row.error) for key, row in (await rows(app)).items()}
    assert found == {
        "velha": ("failed", "Passou de um dia sem conseguir enviar."),
        "nova": ("waiting", None),
        "zap": ("canceled", "O WhatsApp foi desligado."),
    }


async def test_the_record_is_kept_for_a_while(app, box, monkeypatch):
    monkeypatch.setattr(outbox, "_BATCH", 2)
    ana = await person(app, "Ana")
    for number in range(5):
        await put(app, ana, f"velha {number}", status="sent", created_at=utcnow() - timedelta(days=91))
    await put(app, ana, "na fila", created_at=utcnow() - timedelta(days=91))
    await put(app, ana, "nova", status="sent")
    assert await box.expire(90) == 5
    assert sorted(await rows(app)) == ["na fila", "nova"]


async def test_a_problem_is_told_once(app, box):
    ana = await person(app, "Ana")
    assert await set_problem(app.state.db, ana.id, "Bloqueou o robô.")
    assert not await set_problem(app.state.db, ana.id, "Bloqueou o robô.")
    assert await set_problem(app.state.db, ana.id, None)
