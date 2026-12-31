"""Gravações com banco de verdade: índice, limpeza, proteção, clipes, reprodução e permissões.

Tudo acontece na pasta temporária do teste (``settings.data_dir``).
"""

import asyncio
import hashlib
import json
import subprocess
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from backend.cameras.state import board as cameras_board
from backend.core.clock import utcnow
from backend.database.models import AuditLog, Camera, Clip, Recording, StoragePurge
from backend.recorder import storage, worker
from backend.recorder.clips import ClipMaker
from backend.recorder.files import RECORDINGS, Segment
from backend.recorder.index import Index, insert
from backend.recorder.policy import RecordingSettings, effective
from backend.recorder.state import board
from backend.recorder.storage import Disk, StorageKeeper
from tests.media import brightness, brightness_at, fake_segments, record

pytestmark = pytest.mark.integration
NOON = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def ago(**delta) -> datetime:
    return utcnow().replace(microsecond=0) - timedelta(**delta)


async def add_camera(admin, name="Portão", **options) -> uuid.UUID:
    response = await admin.post("/api/v1/cameras", json={"name": name, "main_url": "rtsp://192.168.1.50/live"})
    assert response.status_code == 201, response.text
    camera_id = response.json()["id"]
    if options:
        answer = await admin.put(f"/api/v1/cameras/{camera_id}/options/recording", json=options)
        assert answer.status_code == 200, answer.text
    return uuid.UUID(camera_id)


@pytest.fixture
def data(settings, app):
    return settings.data_dir


@pytest.fixture
def keeper(app, data) -> StorageKeeper:
    return StorageKeeper(app.state.db, app.state.redis, app.state.bus, data)


async def save(app, segments) -> None:
    async with app.state.db.session() as session:
        await insert(session, segments)


async def indexed(app, camera_id) -> list[Segment]:
    async with app.state.db.session() as session:
        rows = await session.execute(
            select(Recording.started_at, Recording.duration_ms, Recording.size)
            .where(Recording.camera_id == camera_id)
            .order_by(Recording.started_at)
        )
        return [Segment(camera_id, *row) for row in rows]


async def policies(app) -> dict:
    async with app.state.db.session() as session:
        return {c.id: effective(c, RecordingSettings()) for c in await session.scalars(select(Camera))}


# ---------------------------------------------------------------- índice


async def test_index_is_rebuilt_from_the_disk(app, admin, data):
    camera_id = await add_camera(admin)
    segments = fake_segments(data, camera_id, NOON, 30) + fake_segments(
        data, camera_id, NOON - timedelta(days=2), 5
    )
    # No banco: um que ainda existe e um que sumiu do disco. O resto só está no disco.
    lost = Segment(camera_id, NOON + timedelta(hours=1), 10_000, 5)
    await save(app, [segments[0], lost])
    assert await Index(app.state.db, data).reconcile([camera_id]) == (34, 1)
    assert await indexed(app, camera_id) == sorted(segments, key=lambda s: s.started_at)
    assert await Index(app.state.db, data).reconcile([camera_id]) == (0, 0)


async def test_index_waits_for_the_database(app, admin, data, monkeypatch):
    camera_id = await add_camera(admin)
    index = Index(app.state.db, data)
    for segment in fake_segments(data, camera_id, NOON, 3):
        index.add(segment)
    index.add(Segment(uuid.uuid4(), NOON, 10_000, 1))  # câmera excluída no meio do caminho
    real = app.state.db.session

    def broken():
        raise ConnectionRefusedError("banco fora do ar")

    monkeypatch.setattr(app.state.db, "session", broken)
    with pytest.raises(ConnectionRefusedError):
        await index.save()
    assert len(index.pending) == 4
    monkeypatch.setattr(app.state.db, "session", real)
    await index.save()
    await index.save()
    assert not index.pending and len(await indexed(app, camera_id)) == 3


# ---------------------------------------------------------------- prazo e proteção


async def test_expired_recordings_go_and_protected_ones_stay(app, admin, data, keeper):
    now = utcnow()
    short = await add_camera(admin, "Curta", retention_days=2)
    normal = await add_camera(admin, "Normal")
    old = {c: fake_segments(data, c, ago(days=5), 6) for c in (short, normal)}
    new = {c: fake_segments(data, c, now - timedelta(hours=1), 2) for c in (short, normal)}
    for group in (old, new):
        for segments in group.values():
            await save(app, segments)
    protected = old[short][2]
    period = {
        "started_at": iso(protected.started_at + timedelta(seconds=2)),
        "ended_at": iso(protected.started_at + timedelta(seconds=5)),
    }
    answer = await admin.post(
        "/api/v1/recordings/locks", json={"camera_id": str(short), "note": " Entrega sumiu ", **period}
    )
    assert answer.status_code == 201 and answer.json()["note"] == "Entrega sumiu"

    assert await keeper.expire(await policies(app)) == 5
    assert [s.key for s in await indexed(app, short)] == [s.key for s in [protected, *new[short]]]
    assert len(await indexed(app, normal)) == 8  # 5 dias ainda está dentro dos 15 do padrão
    assert (data / protected.path).exists() and not (data / old[short][0].path).exists()

    assert (await admin.delete(f"/api/v1/recordings/locks/{answer.json()['id']}")).status_code == 204
    assert await keeper.expire(await policies(app)) == 1
    assert not (data / protected.path).parent.exists()  # a pasta vazia sai junto


async def test_events_only_keeps_a_short_buffer_but_waits_for_the_clip(app, admin, data, keeper):
    camera_id, now = await add_camera(admin, mode="events"), utcnow()
    segments = fake_segments(data, camera_id, ago(minutes=30), 3)
    recent = fake_segments(data, camera_id, ago(minutes=2), 3)
    await save(app, segments + recent)
    needed = segments[1]
    async with app.state.db.session() as session:
        start = needed.started_at + timedelta(seconds=1)
        clip = Clip(camera_id=camera_id, camera_name="x", kind="event", status="waiting", occurred_at=now)
        clip.started_at, clip.ended_at = start, needed.ended_at
        session.add(clip)
    assert await keeper.expire(await policies(app)) == 2
    assert await indexed(app, camera_id) == [needed, *recent]


async def test_camera_with_protected_footage_cannot_be_deleted(app, admin, data, keeper, monkeypatch):
    monkeypatch.setattr(storage, "_PURGE_AFTER", timedelta(0))
    camera_id = await add_camera(admin)
    segments = fake_segments(data, camera_id, ago(hours=1), 2)
    await save(app, segments)
    body = {"camera_id": str(camera_id), "started_at": iso(segments[0].started_at), "ended_at": iso(utcnow())}
    lock = (await admin.post("/api/v1/recordings/locks", json=body)).json()
    refused = await admin.delete(f"/api/v1/cameras/{camera_id}")
    assert refused.status_code == 409 and "Portão tem gravação protegida" in refused.json()["error"]["message"]
    await admin.delete(f"/api/v1/recordings/locks/{lock['id']}")
    assert (await admin.delete(f"/api/v1/cameras/{camera_id}")).status_code == 204
    stranger = data / RECORDINGS / str(uuid.uuid4())  # pasta que o banco não conhece: ninguém mandou apagar
    stranger.mkdir()
    await keeper.purge()
    assert not (data / RECORDINGS / str(camera_id)).exists() and stranger.exists()
    async with app.state.db.session() as session:
        assert await session.scalar(select(func.count()).select_from(StoragePurge)) == 0


async def test_footage_without_a_camera_is_shown_and_removed_on_request(app, admin, data, keeper, empty_recordings):
    """Depois de reinstalar o sistema no mesmo disco, sobram gravações que ninguém consegue ver nem apagar."""
    camera_id = await add_camera(admin)
    mine = fake_segments(data, camera_id, ago(hours=2), 2)
    await save(app, mine)
    await keeper.count(RecordingSettings(), set())
    if (await admin.get("/api/v1/recordings/storage")).json()["lost"]:  # sobras de outros testes
        await admin.delete("/api/v1/recordings/lost")
        await keeper.purge()
    strays = fake_segments(data, uuid.uuid4(), ago(days=3), 3, size=5000)
    old_clip = data / "clips" / "2026-05-10" / str(uuid.uuid4()) / "video.mp4"
    old_clip.parent.mkdir(parents=True)
    old_clip.write_bytes(b"x" * 700)
    personal = data / RECORDINGS / "fotos da família"
    personal.mkdir(exist_ok=True)
    await keeper.count(RecordingSettings(), set())
    state = (await admin.get("/api/v1/recordings/storage")).json()
    assert state["lost"] == {"folders": 2, "bytes": 15_700, "removing": False}

    assert (await admin.delete("/api/v1/recordings/lost")).status_code == 202
    assert (await admin.delete("/api/v1/recordings/lost")).status_code == 202  # pedir de novo não muda nada
    assert (await admin.get("/api/v1/recordings/storage")).json()["lost"]["removing"]
    assert await keeper.purge() == 1
    await keeper.count(RecordingSettings(), set())
    assert (await admin.get("/api/v1/recordings/storage")).json()["lost"] is None
    assert not (data / strays[0].path).exists() and not old_clip.exists()
    assert all((data / s.path).exists() for s in mine) and personal.is_dir()


# ---------------------------------------------------------------- disco cheio


class FakeDisk:
    """Disco de tamanho fixo cujo uso acompanha os arquivos do teste."""

    def __init__(self, data, total: int, others: int = 0) -> None:
        self.data, self.total, self.others = data, total, others

    def __call__(self, _path) -> Disk:
        used = self.others + sum(f.stat().st_size for f in (self.data / RECORDINGS).rglob("*.ts"))
        return Disk(self.total, used, max(0, self.total - used))


@pytest.fixture
def empty_recordings(data):
    """Os testes de espaço contam os arquivos: precisam começar sem os que outros testes deixaram."""
    for file in (data / RECORDINGS).rglob("*.ts"):
        file.unlink()


async def test_full_disk_recycles_the_oldest_and_says_so(app, admin, data, keeper, empty_recordings, monkeypatch):
    a, b = await add_camera(admin, "A"), await add_camera(admin, "B")
    first = fake_segments(data, a, ago(hours=9), 40)
    second = fake_segments(data, b, ago(hours=8), 40)
    fresh = fake_segments(data, a, ago(minutes=30), 16)
    await save(app, first + second + fresh)
    monkeypatch.setattr(storage, "measure", FakeDisk(data, 100_000))
    received = []

    async def listen():
        async for raw in app.state.bus.listen():
            if (message := json.loads(raw))["type"] == "system.storage":
                received.append(message["data"]["code"])

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.1)
    await keeper.guard(RecordingSettings())  # 96% usado: apaga até 94%
    assert len(await indexed(app, a)) == 54 and len(await indexed(app, b)) == 40
    assert (await indexed(app, a))[0] == first[2]
    state = (await admin.get("/api/v1/recordings/storage")).json()
    assert (state["level"], state["code"], state["percent"]) == ("attention", "recycling", 94.0)
    await keeper.guard(RecordingSettings())
    await asyncio.sleep(0.1)
    listening.cancel()
    assert received == ["recycling"]  # avisa uma vez, e não a cada verificação


async def test_disk_full_of_other_things_does_not_destroy_the_last_hour(
    app, admin, data, keeper, empty_recordings, monkeypatch
):
    camera_id = await add_camera(admin)
    await save(app, fake_segments(data, camera_id, ago(hours=5), 3))
    fresh = fake_segments(data, camera_id, ago(minutes=30), 3)
    await save(app, fresh)
    monkeypatch.setattr(storage, "measure", FakeDisk(data, 100_000, others=95_500))
    await keeper.guard(RecordingSettings())
    assert await indexed(app, camera_id) == fresh
    assert (keeper.now.level, keeper.now.code, keeper.stopped) == ("critical", "full", False)
    # Sem espaço nenhum a gravação para, antes de derrubar o banco. Volta quando houver folga.
    disk = FakeDisk(data, 100_000, others=96_500)
    monkeypatch.setattr(storage, "measure", disk)
    await keeper.guard(RecordingSettings())
    assert (keeper.now.code, keeper.stopped) == ("stopped", True)
    disk.others = 95_500
    await keeper.guard(RecordingSettings())
    assert keeper.stopped  # uma folga pequena ainda não basta
    disk.others = 90_000
    await keeper.guard(RecordingSettings())
    assert not keeper.stopped


async def test_storage_estimate(app, admin, keeper, monkeypatch):
    always, events = await add_camera(admin, "Sempre"), await add_camera(admin, "Eventos", mode="events")
    assert keeper.now.recordings is None  # antes de contar não se sabe, e isso é diferente de zero
    # 10 Mbps em cada câmera. A que só guarda eventos não faz o disco encher.
    for camera_id in (always, events):
        start = ago(minutes=30)
        pieces = [Segment(camera_id, start + timedelta(seconds=10 * n), 10_000, 12_500_000) for n in range(10)]
        await save(app, pieces)
    monkeypatch.setattr(storage, "measure", lambda _: Disk(10**12, 5 * 10**10, 95 * 10**10))
    await keeper.count(RecordingSettings(), {always})
    state = (await admin.get("/api/v1/recordings/storage")).json()
    assert state["recordings"] == 250_000_000 and {c["id"] for c in state["cameras"]} == {str(always), str(events)}
    assert state["per_day"] == 108_000_000_000 and state["fits_days"] == 8.3


# ---------------------------------------------------------------- linha do tempo e reprodução


async def test_days_and_timeline_follow_the_local_clock(app, admin, data):
    camera_id = await add_camera(admin)
    # 02:59:50 em UTC ainda é o dia anterior em São Paulo.
    edge = datetime(2026, 5, 10, 2, 59, 50, tzinfo=UTC)
    await save(app, fake_segments(data, camera_id, edge, 1) + fake_segments(data, camera_id, NOON, 6))
    await save(app, fake_segments(data, camera_id, NOON + timedelta(minutes=5), 3))
    days = (await admin.get("/api/v1/recordings/days", params={"camera_id": str(camera_id)})).json()
    assert days == ["2026-05-09", "2026-05-10"]
    hour = timedelta(hours=1)
    period = {"camera_id": str(camera_id), "from": iso(NOON - hour), "to": iso(NOON + hour)}
    line = (await admin.get("/api/v1/recordings/timeline", params=period)).json()
    assert [(s["started_at"], s["ended_at"]) for s in line["spans"]] == [
        ("2026-05-10T12:00:00Z", "2026-05-10T12:01:00Z"),
        ("2026-05-10T12:05:00Z", "2026-05-10T12:05:30Z"),
    ]
    wrong = {**period, "to": period["from"]}
    assert (await admin.get("/api/v1/recordings/timeline", params=wrong)).status_code == 422
    assert (await admin.get("/api/v1/recordings/timeline", params={**period, "from": "ontem"})).status_code == 422


async def test_playback_is_audited_once_and_serves_the_files(app, admin, data):
    camera_id = await add_camera(admin)
    segments = record(data, camera_id, NOON, 10)
    await save(app, segments)
    start, end = NOON + timedelta(seconds=3), NOON + timedelta(minutes=9)
    period = {"camera_id": str(camera_id), "from": iso(start), "to": iso(end)}
    for _ in range(2):
        answer = await admin.get("/api/v1/recordings/playlist.m3u8", params=period)
    assert answer.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    addresses = [line for line in answer.text.splitlines() if line.startswith("/api")]
    assert len(addresses) == 4
    piece = await admin.get(addresses[0])
    assert piece.content == (data / segments[1].path).read_bytes()
    assert piece.headers["cache-control"] == "private, max-age=86400"
    part = await admin.get(addresses[0], headers={"range": "bytes=0-187"})
    assert part.status_code == 206 and part.content[0] == 0x47
    async with app.state.db.session() as session:
        viewed = select(func.count()).select_from(AuditLog).where(AuditLog.action == "recording.viewed")
        assert await session.scalar(viewed) == 1
    empty = {**period, "from": iso(NOON - timedelta(hours=2)), "to": iso(NOON - timedelta(hours=1))}
    assert (await admin.get("/api/v1/recordings/playlist.m3u8", params=empty)).status_code == 404


async def test_segment_address_cannot_escape_the_folder(app, admin, data):
    camera_id = await add_camera(admin)
    (segment,) = fake_segments(data, camera_id, NOON, 1)
    (data / "segredo.ts").write_text("x")
    base, name = f"/api/v1/recordings/segments/{camera_id}", segment.path.name
    assert (await admin.get(f"{base}/2026-05-10/12/{name}")).status_code == 200
    for path in (
        f"{base}/2026-05-10/13/{name}",
        f"{base}/2026-05-10/12/..%2f..%2f..%2f..%2fsegredo.ts",
        f"{base}/..%2f..%2f../12/segredo.ts",
        f"{base}/2026-05-10/12/segredo.ts",
        f"{base}/2026-05-10/%2e%2e/{name}",
    ):
        assert (await admin.get(path)).status_code == 404, path


async def test_in_production_the_proxy_sends_the_file(app, admin, data, monkeypatch):
    camera_id = await add_camera(admin)
    (segment,) = fake_segments(data, camera_id, NOON, 1)
    monkeypatch.setattr(app.state.settings, "environment", "production")
    answer = await admin.get(f"/api/v1/recordings/segments/{camera_id}/2026-05-10/12/{segment.path.name}")
    assert answer.headers["x-accel-redirect"] == f"/_media/{segment.path}" and answer.content == b""


# ---------------------------------------------------------------- clipes


async def finished(app, data, clip_id: str) -> Clip:
    maker = ClipMaker(app.state.db, app.state.bus, data)
    await maker.work()
    async with app.state.db.session() as session:
        return await session.get_one(Clip, uuid.UUID(clip_id))


async def export(admin, camera_id, start: datetime, seconds: float) -> str:
    body = {
        "camera_id": str(camera_id),
        "started_at": iso(start),
        "ended_at": iso(start + timedelta(seconds=seconds)),
    }
    answer = await admin.post("/api/v1/clips", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


async def change(app, *where, **values) -> None:
    async with app.state.db.session() as session:
        await session.execute(update(Clip).where(*where).values(**values))


async def test_moment_becomes_a_clip_with_the_right_margins(app, admin, data, tmp_path):
    camera_id, start = await add_camera(admin, pre_seconds=4, post_seconds=6), ago(seconds=40)
    await save(app, record(data, camera_id, start, 20))
    moment = start + timedelta(seconds=9.5)
    answer = await admin.post(
        "/api/v1/clips", json={"camera_id": str(camera_id), "at": iso(moment), "title": "Queda"}
    )
    assert answer.status_code == 201 and answer.json()["status"] == "waiting"
    clip = await finished(app, data, answer.json()["id"])
    assert (clip.status, clip.error, clip.codec, clip.width, clip.missing_ms) == ("ready", None, "h264", 160, 0)
    # Começa no quadro-chave anterior a 4 s antes e termina exatamente 6 s depois.
    assert clip.started_at == start + timedelta(seconds=5) and clip.ended_at == moment + timedelta(seconds=6)
    assert abs(clip.duration_ms - 10_500) <= 110

    base = f"/api/v1/clips/{clip.id}"
    video = await admin.get(f"{base}/video.mp4", params={"download": "true"})
    assert video.headers["content-type"] == "video/mp4" and "portao_" in video.headers["content-disposition"]
    assert clip.details["sha256"] == hashlib.sha256(video.content).hexdigest()
    movie, photo, first = tmp_path / "v.mp4", tmp_path / "p.jpg", tmp_path / "f.png"
    movie.write_bytes(video.content)
    photo.write_bytes((await admin.get(f"{base}/photo.jpg")).content)
    # O brilho de cada quadro conta o tempo: a foto é do instante pedido, e não do começo do clipe.
    assert abs(brightness(photo) - brightness_at(9.5)) <= 2.5
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(movie), "-frames:v", "1", str(first)], check=True)
    assert abs(brightness(first) - brightness_at(5)) <= 2.5
    assert (await admin.get(f"{base}/thumb.jpg")).content[:2] == b"\xff\xd8"


async def test_clip_waits_for_the_end_of_the_period(app, admin, data):
    camera_id, now = await add_camera(admin), utcnow()
    clip_id = (await admin.post("/api/v1/clips", json={"camera_id": str(camera_id), "at": iso(now)})).json()["id"]
    assert (await finished(app, data, clip_id)).status == "waiting"  # ainda faltam os 45 s seguintes
    await change(app, started_at=now - timedelta(seconds=30), ended_at=now - timedelta(seconds=10))
    assert (await finished(app, data, clip_id)).status == "waiting"  # o último pedaço ainda não fechou
    await change(app, started_at=now - timedelta(seconds=90), ended_at=now - timedelta(seconds=60))
    clip = await finished(app, data, clip_id)  # passou do prazo e não há imagem nenhuma
    assert (clip.status, clip.error) == ("failed", "Não há gravação neste período.")


async def test_export_with_a_gap_tells_what_is_missing(app, admin, data):
    camera_id, start = await add_camera(admin), ago(minutes=5)
    segments = record(data, camera_id, start, 20)
    await save(app, segments[:3] + segments[7:])  # faltam 8 s no meio
    clip = await finished(app, data, await export(admin, camera_id, start, 20))
    assert (clip.status, clip.missing_ms, len(clip.details["gaps"])) == ("ready", 8000, 1)
    assert abs(clip.duration_ms - 12_000) <= 110
    listed = (await admin.get("/api/v1/clips", params={"kind": "export"})).json()["items"][0]
    assert listed["id"] == str(clip.id) and listed["expires_at"] is not None


async def test_two_recorders_at_once_do_not_repeat_images(app, admin, data):
    """Durante uma atualização, o gravador novo e o antigo gravam juntos por alguns segundos."""
    camera_id, start = await add_camera(admin), ago(minutes=5)
    await save(app, record(data, camera_id, start, 10))
    await save(app, record(data, camera_id, start + timedelta(seconds=7), 10))
    clip = await finished(app, data, await export(admin, camera_id, start, 17))
    assert (clip.status, clip.missing_ms) == ("ready", 0) and abs(clip.duration_ms - 17_000) <= 110


async def test_interrupted_job_is_taken_again(app, admin, data):
    camera_id, start = await add_camera(admin), ago(minutes=5)
    await save(app, record(data, camera_id, start, 6))
    clip_id = await export(admin, camera_id, start, 6)
    await change(app, status="processing", attempts=1, updated_at=utcnow() - timedelta(seconds=30))
    assert (await finished(app, data, clip_id)).status == "processing"  # outro gravador pode estar fazendo
    await change(app, status="processing", attempts=1, updated_at=utcnow() - timedelta(seconds=120))
    assert (await finished(app, data, clip_id)).status == "ready"


async def test_clips_expire_unless_protected(app, admin, data, keeper):
    camera_id, start = await add_camera(admin), ago(minutes=5)
    await save(app, record(data, camera_id, start, 4))
    loose, kept = [await export(admin, camera_id, start, 4) for _ in range(2)]
    await finished(app, data, loose)
    path = f"/api/v1/clips/{kept}"
    assert (await admin.patch(path, json={"protected": True})).json()["expires_at"] is None
    assert (await admin.delete(path)).status_code == 409
    await change(app, ~Clip.protected, expires_at=utcnow() - timedelta(minutes=1))
    assert await keeper.expire_clips(RecordingSettings()) == 1
    assert [c["id"] for c in (await admin.get("/api/v1/clips")).json()["items"]] == [kept]
    # Liberado, ganha alguns dias antes de sair: ninguém perde um vídeo por um toque errado.
    assert (await admin.patch(path, json={"protected": False})).json()["expires_at"]
    assert await keeper.expire_clips(RecordingSettings()) == 0
    assert (await admin.delete(path)).status_code == 204


async def test_requests_that_make_no_sense_are_refused(app, admin, data):
    camera_id, now = await add_camera(admin), utcnow()

    async def ask(**body):
        return await admin.post("/api/v1/clips", json={"camera_id": str(camera_id), **body})

    earlier = iso(now - timedelta(minutes=2))
    assert (await ask()).status_code == 422
    assert (await ask(at=iso(now), started_at=earlier, ended_at=iso(now))).status_code == 422
    assert (await ask(at=iso(now + timedelta(hours=1)))).status_code == 422
    nothing = await ask(started_at=earlier, ended_at=iso(now))
    assert nothing.json()["error"]["message"] == "Não há gravação neste período."
    long = await ask(started_at=iso(now - timedelta(hours=9)), ended_at=iso(now))
    assert "até 6 horas" in long.json()["error"]["message"]
    await admin.put(f"/api/v1/cameras/{camera_id}/options/recording", json={"mode": "off"})
    assert (await ask(at=iso(now))).status_code == 409
    lock = {"camera_id": str(camera_id), "started_at": earlier, "ended_at": iso(now)}
    assert (await admin.post("/api/v1/recordings/locks", json=lock)).status_code == 422


# ---------------------------------------------------------------- permissões


async def _enter(admin, new_browser, role: str):
    """Cria uma pessoa com o perfil e devolve o navegador dela, já com a senha provisória trocada."""
    first, final = "cancela-verde-31", "cancela-roxa-32"
    body = {"username": role, "full_name": role.title(), "role": role, "password": first}
    assert (await admin.post("/api/v1/users", json=body)).status_code == 201
    browser = new_browser()
    await browser.login(role, first)
    await browser.post("/api/v1/auth/password", json={"current_password": first, "new_password": final})
    assert (await browser.login(role, final)).status_code == 200
    return browser


async def test_who_can_do_what(app, admin, data, new_browser):
    camera_id, start = await add_camera(admin), ago(minutes=5)
    await save(app, record(data, camera_id, start, 4))
    clip_id = await export(admin, camera_id, start, 4)
    await finished(app, data, clip_id)
    anonymous = new_browser()
    viewer, operator = await _enter(admin, new_browser, "viewer"), await _enter(admin, new_browser, "operator")
    for path in (f"/api/v1/recordings/days?camera_id={camera_id}", f"/api/v1/clips/{clip_id}/video.mp4"):
        assert [(await b.get(path)).status_code for b in (anonymous, viewer, operator)] == [401, 403, 200]
    assert (await viewer.get("/api/v1/recordings/status")).status_code == 200  # saber se está gravando, sim
    assert await export(operator, camera_id, start, 4)
    assert (await operator.delete(f"/api/v1/clips/{clip_id}")).status_code == 403
    assert (await operator.delete("/api/v1/recordings/lost")).status_code == 403
    options = f"/api/v1/cameras/{camera_id}/options/recording"
    assert (await operator.put(options, json={"mode": "off"})).status_code == 403


async def test_options_and_settings_are_validated(app, admin):
    camera_id = await add_camera(admin)
    path = f"/api/v1/cameras/{camera_id}/options/recording"
    assert (await admin.get(path)).json()["mode"] == "continuous"
    refused = (await admin.put(path, json={"mode": "events", "retention_days": 0})).json()["error"]
    assert refused["fields"] == {"retention_days": "O valor mínimo é 1."}
    assert (await admin.put(path, json={"mode": "events"})).json()["mode"] == "events"
    assert (await admin.get(path.replace("recording", "inexistente"))).status_code == 404
    values = {**RecordingSettings().model_dump(), "warn_percent": 96, "limit_percent": 95}
    bad = await admin.put("/api/v1/system/settings/recording", json=values)
    # A recusa vale para a combinação dos valores: não é de um campo só, então vai na mensagem.
    assert bad.status_code == 422
    assert bad.json()["error"] == {"code": "invalid", "message": "O aviso precisa vir antes do limite"}


# ---------------------------------------------------------------- serviço


class FakeCapture:
    """Mesma interface da captura, sem abrir o FFmpeg."""

    def __init__(self, plan, name, folder, deliver, **_):
        self.plan, self.name, self.deliver = plan, name, deliver
        self.allowed, self.stopped, self.kbps = asyncio.Event(), False, 800

    def refresh(self):
        pass

    def public(self):
        state = "recording" if self.allowed.is_set() else "waiting"
        return {"state": state, "since": NOON, "detail": None, "last_at": NOON, "kbps": self.kbps}

    async def stop(self):
        self.stopped = True


@pytest.fixture
async def recorder(settings, app, monkeypatch):
    monkeypatch.setattr(worker, "Capture", FakeCapture)
    service = worker.RecorderWorker(settings)
    yield service
    await service.cleanup()
    await service.redis.aclose()
    await service.db.close()


async def _camera_status(app, camera_id, status: str, code: str | None = None):
    value = {"status": status, "since": NOON, "code": code, "reason": None, "kbps": None}
    await cameras_board.write(app.state.redis, {camera_id: value})


async def _states(admin) -> dict[str, str]:
    cameras = (await admin.get("/api/v1/recordings/status")).json()["cameras"]
    return {camera_id: value["state"] for camera_id, value in cameras.items()}


async def test_service_records_what_the_registry_says(app, admin, recorder):
    first, second = await add_camera(admin, "Um"), await add_camera(admin, "Dois", mode="off")
    third = await add_camera(admin, "Três")
    await _camera_status(app, first, "online")
    await _camera_status(app, third, "offline", "credentials")
    await recorder.follow()
    assert set(recorder.captures) == {first, third}
    assert recorder.captures[first].allowed.is_set() and not recorder.captures[third].allowed.is_set()
    assert await _states(admin) == {str(first): "recording", str(second): "off", str(third): "waiting"}

    async def reload():
        recorder._reload = True
        await recorder.follow()
        await asyncio.sleep(0)

    # Mudar o prazo de guarda não interrompe a gravação. Trocar a senha reabre a captura.
    same = recorder.captures[first]
    await admin.put(f"/api/v1/cameras/{first}/options/recording", json={"retention_days": 3})
    await reload()
    assert recorder.captures[first] is same and recorder.policies[first].keep.days == 3
    await admin.patch(f"/api/v1/cameras/{first}", json={"password": "outra"})
    await reload()
    assert recorder.captures[first] is not same and same.stopped

    await admin.delete(f"/api/v1/cameras/{first}")
    await reload()
    assert set(recorder.captures) == {third}
    assert str(first) not in await board.read_all(app.state.redis)


async def test_service_goes_on_without_database_or_redis(app, admin, recorder, monkeypatch):
    camera_id = await add_camera(admin)
    await _camera_status(app, camera_id, "online")
    await recorder.follow()
    kept = recorder.captures[camera_id]

    def broken(*_args, **_kwargs):
        raise ConnectionRefusedError("fora do ar")

    recorder._reload = True
    monkeypatch.setattr(recorder.db, "session", broken)
    monkeypatch.setattr(cameras_board, "read_all", broken)
    await recorder.follow()
    assert recorder.captures[camera_id] is kept and kept.allowed.is_set() and not kept.stopped


async def test_service_stops_when_there_is_no_space(app, admin, recorder):
    camera_id = await add_camera(admin)
    await _camera_status(app, camera_id, "online")
    await recorder.follow()
    capture = recorder.captures[camera_id]
    recorder.keeper.stopped = True
    await recorder.follow()
    await asyncio.sleep(0)
    assert not recorder.captures and capture.stopped
    assert await _states(admin) == {str(camera_id): "full"}
    recorder.keeper.stopped = False
    await recorder.follow()
    assert camera_id in recorder.captures
