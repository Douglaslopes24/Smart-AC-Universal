"""A foto do momento, tirada da gravação que ainda está em andamento."""

import asyncio
import json
import uuid
from datetime import timedelta

import pytest

from backend.database.models import Camera, Clip
from backend.recorder import clips, glance, moments
from backend.recorder.files import open_folder
from backend.recorder.glance import Glance
from backend.recorder.index import insert
from tests.media import brightness, brightness_at, record, reopen
from tests.test_recordings_api import add_camera, ago

pytestmark = [pytest.mark.integration, pytest.mark.media]


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(glance, "_WAITS", (0.0, 0.05, 0.05))


async def nothing(_: uuid.UUID) -> None:
    return None


async def order(app, camera_id: uuid.UUID, at, **more) -> Clip:
    async with app.state.db.session() as session:
        camera = await session.get_one(Camera, camera_id)
        clip = clips.request(
            session, camera, occurred_at=at, started_at=at - timedelta(seconds=15),
            ended_at=at + timedelta(seconds=45), **{"kind": "event", **more},
        )  # fmt: skip
        await session.flush()
        await session.refresh(clip)
    return clip


async def heard(app, seconds: float = 1) -> list[dict]:
    found = []
    try:
        async with asyncio.timeout(seconds):
            async for raw in app.state.bus.listen():
                found.append(json.loads(raw))
    except TimeoutError:
        pass
    return found


async def test_the_photo_comes_out_of_the_file_still_being_written(
    app, admin, settings, tmp_path, quick, monkeypatch
):
    camera_id, start = uuid.UUID(str(await add_camera(admin))), ago(seconds=12)
    (segment,) = record(settings.data_dir, camera_id, start, 12, each=12)
    clip = await order(app, camera_id, start + timedelta(seconds=7.5))
    path = f"/api/v1/clips/{clip.id}"
    assert (await admin.get(f"{path}/photo.jpg")).status_code == 404

    # Na primeira tentativa o arquivo ainda não está lá.
    tries, find = [], moments.find
    opened = reopen(settings.data_dir, segment)
    opened.rename(hidden := tmp_path / "escondido.ts")

    async def later(*args):
        if tries:
            hidden.rename(opened)
        tries.append(await find(*args))
        return tries[-1]

    monkeypatch.setattr(moments, "find", later)
    listening = asyncio.create_task(heard(app))
    await asyncio.sleep(0.1)
    early = Glance(app.state.db, app.state.bus, settings.data_dir, nothing)
    assert await early.look(clip.id)
    assert tries[0] is None and len(tries) == 2
    (told,) = await listening
    assert told["type"] == "recording.clip"
    assert (told["data"]["id"], told["data"]["status"], told["data"]["photo"]) == (str(clip.id), "waiting", True)

    photo = await admin.get(f"{path}/photo.jpg")
    assert photo.status_code == 200 and "max-age=30" in photo.headers["cache-control"]
    (tmp_path / "p.jpg").write_bytes(photo.content)
    assert abs(brightness(tmp_path / "p.jpg") - brightness_at(7.5)) <= 2.5
    assert (await admin.get(f"{path}/video.mp4")).json()["error"]["code"] == "not_ready"
    folder = settings.data_dir / "clips" / f"{clip.created_at:%Y-%m-%d}" / str(clip.id)
    assert sorted(file.name for file in folder.iterdir()) == ["photo.jpg", "thumb.jpg"]


async def test_a_moment_already_filed_is_found_in_the_index(app, admin, settings, tmp_path, quick):
    camera_id, start = uuid.UUID(str(await add_camera(admin))), ago(seconds=20)
    async with app.state.db.session() as session:
        await insert(session, record(settings.data_dir, camera_id, start, 12))
    clip = await order(app, camera_id, start + timedelta(seconds=5), kind="moment")
    assert await Glance(app.state.db, app.state.bus, settings.data_dir, nothing).look(clip.id)
    (tmp_path / "p.jpg").write_bytes((await admin.get(f"/api/v1/clips/{clip.id}/photo.jpg")).content)
    assert abs(brightness(tmp_path / "p.jpg") - brightness_at(5)) <= 2.5


@pytest.mark.parametrize("before", [0.02, 0.09, 0.3])
async def test_the_last_picture_of_a_file_lasts_until_the_next_one(app, admin, settings, tmp_path, quick, before):
    """O instante pode cair depois do último quadro do arquivo: vale a imagem que estava na tela."""
    camera_id, start = uuid.UUID(str(await add_camera(admin))), ago(seconds=20)
    async with app.state.db.session() as session:
        await insert(session, record(settings.data_dir, camera_id, start, 4, each=4))
    clip = await order(app, camera_id, start + timedelta(seconds=4 - before))
    assert await Glance(app.state.db, app.state.bus, settings.data_dir, nothing).look(clip.id)
    (tmp_path / "p.jpg").write_bytes((await admin.get(f"/api/v1/clips/{clip.id}/photo.jpg")).content)
    assert abs(brightness(tmp_path / "p.jpg") - brightness_at(4 - before)) <= 4


async def test_without_a_recording_the_camera_is_asked(app, admin, settings, tmp_path, quick):
    camera_id = uuid.UUID(str(await add_camera(admin)))
    clip = await order(app, camera_id, ago(seconds=1))
    asked = []
    picture = tmp_path / "agora.jpg"
    # Do tamanho de uma foto de verdade: com poucos bytes, o FFmpeg aceita o que recusaria em uma maior.
    frame = ("-f", "lavfi", "-i", "testsrc2=s=1280x720,noise=alls=20", "-frames:v", "1", "-q:v", "4", str(picture))
    await (await asyncio.create_subprocess_exec("ffmpeg", "-v", "error", *frame)).wait()
    assert picture.stat().st_size > 50_000

    async def now(camera: uuid.UUID) -> bytes:
        asked.append(camera)
        return picture.read_bytes()

    assert await Glance(app.state.db, app.state.bus, settings.data_dir, now).look(clip.id)
    assert asked == [camera_id]
    assert (await admin.get(f"/api/v1/clips/{clip.id}/thumb.jpg")).content[:2] == b"\xff\xd8"


async def test_what_has_no_photo_is_left_for_later(app, admin, settings, quick):
    camera_id = uuid.UUID(str(await add_camera(admin)))
    # Um arquivo sem nada dentro, como o de um gravador que acabou de começar.
    empty = settings.data_dir / "recordings" / ".open" / "gravador" / open_folder(camera_id) / "20270101T000000Z.ts"
    empty.parent.mkdir(parents=True)
    empty.touch()
    quiet = Glance(app.state.db, app.state.bus, settings.data_dir, nothing)
    assert not await quiet.look((await order(app, camera_id, ago(seconds=1))).id)
    assert not await quiet.look((await order(app, camera_id, ago(seconds=1), kind="export")).id)
    assert not await quiet.look(uuid.uuid4())
    # Um aviso estragado, ou um excesso deles, não derruba o gravador.
    for clip_id in ("x", *(str(uuid.uuid4()) for _ in range(300))):
        quiet.want(clip_id)
    working = asyncio.create_task(quiet.run())
    await asyncio.sleep(0.5)
    assert quiet._wanted.empty() and not working.done()
    working.cancel()
