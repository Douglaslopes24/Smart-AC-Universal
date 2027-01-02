"""A foto e o vídeo que vão para o celular, feitos com o FFmpeg de verdade."""

import asyncio
import json
import os
import subprocess
import time
from datetime import timedelta
from pathlib import Path

import pytest

from backend.cameras.go2rtc import CameraUnreachableError
from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import Clip, ObjectTrack
from backend.notifications import media
from backend.notifications.media import MediaDesk, beside, marked
from backend.recorder.files import AFTERWARDS, clip_folder
from backend.tracking.files import photo_path
from tests.fakes.forms import mp4_boxes
from tests.media import brightness, brightness_at, record, reopen
from tests.test_behavior_api import happened

pytestmark = pytest.mark.media
START = utcnow().replace(microsecond=0) - timedelta(minutes=5)
# Uma pessoa pequena, à esquerda.
BOX = [0.1, 0.4, 0.05, 0.2]


def ffmpeg(*args: object) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def probe(path: Path) -> list[dict]:
    answer = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_streams", str(path)], check=True, capture_output=True
    )
    return json.loads(answer.stdout)["streams"]


def pixel(image: Path, x: float, y: float) -> tuple[int, ...]:
    """A cor em um ponto, em frações da imagem."""
    crop = f"crop=2:2:{x}*iw:{y}*ih,scale=1:1,format=rgb24"
    answer = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(image), "-vf", crop, "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    )  # fmt: skip
    return tuple(answer.stdout)


def reddish(color: tuple[int, ...]) -> bool:
    red, green, blue = color
    return red > 180 and green < 120 and blue < 120


@pytest.fixture(scope="module")
def footage(tmp_path_factory) -> Path:
    """Trinta segundos em que o brilho conta a hora, em Full HD e com som."""
    folder = tmp_path_factory.mktemp("video")
    ffmpeg(
        "-f", "lavfi", "-i", "color=gray:s=1920x1080:r=10:d=20", "-f", "lavfi", "-i", "sine=d=20",
        "-vf", "geq=lum='20+mod(N,200)':cb=128:cr=128:i=none,format=yuv420p".replace(":i=none", ""),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-bf", "2", "-g", "10", "-c:a", "aac",
        "-shortest", folder / "video.mp4",
    )  # fmt: skip
    return folder


async def nowhere(*_) -> None:
    """Não há gravação do instante."""


@pytest.fixture
def desk(tmp_path) -> MediaDesk:
    return MediaDesk(tmp_path / "data", tmp_path / "work", nowhere)


def clip_at(desk: MediaDesk, footage: Path, at, **changes) -> Clip:
    """Um clipe pronto, com a foto do instante ``at``."""
    values = {
        "id": uuid7(), "camera_id": uuid7(), "camera_name": "Portão", "kind": "event", "status": "ready",
        "occurred_at": at, "started_at": START, "ended_at": START + timedelta(seconds=20), "duration_ms": 20_000,
        "missing_ms": 0, "created_at": START,
    }  # fmt: skip
    clip = Clip(**{**values, **changes})
    folder = desk.data_dir / clip_folder(clip.id, clip.created_at)
    folder.mkdir(parents=True)
    (folder / "video.mp4").symlink_to(footage / "video.mp4")
    moment = (at - START).total_seconds()
    ffmpeg("-ss", moment, "-i", footage / "video.mp4", "-frames:v", "1", folder / "photo.jpg")
    ffmpeg("-i", folder / "photo.jpg", "-vf", "scale=480:-2", folder / "thumb.jpg")
    return clip


async def test_the_person_is_outlined_and_enlarged(desk, footage):
    at = START + timedelta(seconds=8)
    clip = clip_at(desk, footage, at)
    photo = await desk.scene(happened(clip.camera_id, at, box=BOX, level="critical"), clip)
    (stream,) = probe(photo)
    assert (stream["width"], stream["height"]) == (1280, 720)
    assert reddish(pixel(photo, 0.125, 0.4005))  # em cima da pessoa
    assert reddish(pixel(photo, 0.1005, 0.5))  # ao lado
    assert not reddish(pixel(photo, 0.125, 0.5))  # por dentro, limpa
    # Ampliada no canto oposto, com a mesma cor em volta.
    large = marked((1920, 1080), BOX, "0xE5484D")
    assert "overlay=W-w-6:H-h-6" in large or "overlay=W-w-6:6" in large
    assert reddish(pixel(photo, 0.993, 0.9 if "H-h" in large else 0.1))


def test_a_person_already_large_is_not_enlarged():
    assert "overlay" not in marked((1920, 1080), [0.2, 0.1, 0.4, 0.85], "red")
    assert "drawbox" not in marked((640, 360), None, "red")
    # Nas bordas, o recorte não sai da imagem.
    for box in ([0, 0, 0.02, 0.05], [0.98, 0.95, 0.02, 0.05]):
        crop = marked((1920, 1080), box, "red").split("crop=")[1].split(",")[0]
        width, height, left, top = map(int, crop.split(":"))
        assert (left >= 0, left + width <= 1920, top >= 0, top + height <= 1080) == (True,) * 4


async def test_another_moment_of_the_same_video_has_its_own_photo(desk, footage):
    """O vídeo é dividido com um acontecimento de 6 segundos antes, e a foto do clipe é daquele."""
    clip = clip_at(desk, footage, START + timedelta(seconds=5))
    event = happened(clip.camera_id, START + timedelta(seconds=11), box=BOX)
    photo = await desk.scene(event, clip)
    assert abs(brightness(photo) - brightness_at(11)) < 12
    assert (
        reddish(pixel(photo, 0.125, 0.4005)) or pixel(photo, 0.125, 0.4005)[0] > 200
    )  # laranja, o nível é suspeito


async def test_a_moment_of_a_video_not_ready_comes_out_of_the_recording(desk, footage, tmp_path):
    """O vídeo é dividido com um acontecimento de antes e só fica pronto depois. A cena deste já está no disco."""
    clip = clip_at(desk, footage, START + timedelta(seconds=5), status="waiting")
    (segment,) = record(tmp_path, clip.camera_id, START, 12, each=12)
    opened, asked = reopen(tmp_path, segment), []

    async def find(camera, moment):
        asked.append((camera, moment))
        return opened, (moment - START).total_seconds()

    event = happened(clip.camera_id, START + timedelta(seconds=8.7), box=BOX)
    desk.find = find
    photo = await desk.scene(event, clip)
    assert asked == [(clip.camera_id, event.occurred_at)]
    # Longe do contorno e da pessoa ampliada. O instante pedido, e não o do quadro-chave seguinte.
    corner = tmp_path / "canto.jpg"
    ffmpeg("-i", photo, "-vf", "crop=iw/3:ih/5:iw/3:0", corner)
    assert abs(brightness(corner) - brightness_at(8.7)) <= 2.5
    # Uma foto tirada depois não serve para apontar: a da gravação, sim.
    (desk.folder(clip) / AFTERWARDS).touch()
    same = happened(clip.camera_id, clip.occurred_at, box=BOX)
    assert await desk.scene(same, clip) is not None and asked[-1][1] == clip.occurred_at
    desk.find = nowhere
    assert await desk.scene(happened(clip.camera_id, clip.occurred_at, box=BOX), clip) is None


async def test_the_last_instant_of_a_recording_has_a_picture_too(desk, tmp_path):
    (segment,) = record(tmp_path, uuid7(), START, 4, each=4)
    event = happened(segment.camera_id, START + timedelta(seconds=3.98), box=None)

    async def find(_, moment):
        return tmp_path / segment.path, (moment - START).total_seconds()

    desk.find = find
    assert abs(brightness(await desk.scene(event, None)) - brightness_at(3.98)) <= 4


async def test_without_the_moment_the_place_and_the_person_go_together(desk, footage, tmp_path):
    at, camera, asked = START + timedelta(seconds=8), uuid7(), []
    track = ObjectTrack(id=uuid7(), camera_id=camera, started_at=at, photo=True)
    event = happened(camera, at, box=BOX, level="critical")
    now = tmp_path / "agora.jpg"
    ffmpeg("-i", footage / "video.mp4", "-frames:v", "1", now)

    async def live() -> Path | None:
        asked.append(1)
        return now if now.exists() else None

    # Só o lugar, como está agora, sem apontar ninguém.
    place = await desk.around(event, None, track, live)
    assert not reddish(pixel(place, 0.125, 0.4005))
    # Com a foto de quem foi visto, ela vai grande para o canto, e o resto da imagem é o lugar.
    alone = desk.data_dir / photo_path(track.id, camera, at)
    alone.parent.mkdir(parents=True)
    ffmpeg("-i", footage / "video.mp4", "-frames:v", "1", "-vf", "crop=40:60,negate", alone)
    os.utime(now, (1, 1))
    both = await desk.around(event, None, track, live)
    (stream,) = probe(both)
    assert (stream["width"], stream["height"]) == (1280, 720)
    assert pixel(both, 0.5, 0.5)[0] < 60 and pixel(both, 0.95, 0.9)[0] > 180
    assert reddish(pixel(both, 1 - 7.5 / 1280, 0.9))
    # A câmera não respondeu: fica a pessoa. Sem ela, nada.
    now.unlink()
    assert await desk.around(event, None, track, live) == alone
    assert await desk.around(event, None, None, live) is None
    # Havendo uma foto do mesmo lugar, a câmera nem é procurada.
    clip, asked[:] = clip_at(desk, footage, START + timedelta(seconds=5), camera_id=camera), []
    assert await desk.around(event, clip, None, live) is not None and not asked


def test_the_person_beside_the_place_fits_in_the_picture():
    for alone in ((35, 63), (400, 900), (900, 200), (8, 8)):
        scale = beside((768, 576), alone, "red").split("[1]scale=")[1].split(":flags")[0]
        width, height = map(int, scale.split(":"))
        assert width <= 768 * 0.361 and height <= 576 * 0.561
        assert max(width / alone[0], height / alone[1]) <= 3.05


async def test_everybody_shares_the_same_file(desk, footage, monkeypatch):
    at, calls = START + timedelta(seconds=8), []
    clip = clip_at(desk, footage, at)
    event, run = happened(clip.camera_id, at, box=BOX), media._ffmpeg

    async def counted(*args, **options):
        calls.append(args)
        return await run(*args, **options)

    monkeypatch.setattr(media, "_ffmpeg", counted)
    photos = await asyncio.gather(*(desk.scene(event, clip) for _ in range(5)))
    assert len({str(photo) for photo in photos}) == 1
    assert len(calls) == 1


async def test_the_video_opens_on_any_phone(desk, footage):
    at = START + timedelta(seconds=18)
    clip = clip_at(desk, footage, at)
    video = await desk.video(happened(clip.camera_id, at), clip)
    assert (video.width, video.height) == (1280, 720)
    assert 16.5 < video.seconds < 17.5  # quinze segundos antes do acontecimento, até o fim
    picture, sound = probe(video.path)
    assert (picture["codec_name"], picture["profile"], picture["pix_fmt"]) == ("h264", "Main", "yuv420p")
    assert picture["has_b_frames"] == 0
    assert (sound["codec_name"], sound["channels"]) == ("aac", 1)
    boxes = mp4_boxes(video.path.read_bytes())
    assert boxes.index("moov") < boxes.index("mdat")
    (thumb,) = probe(video.thumb)
    assert max(thumb["width"], thumb["height"]) == 320


async def test_h265_from_the_camera_is_converted(desk, footage, tmp_path):
    at = START + timedelta(seconds=3)
    clip = clip_at(desk, footage, at, duration_ms=4000)
    source = desk.folder(clip) / "video.mp4"
    source.unlink()
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=s=640x480:r=25:d=4", "-c:v", "libx265", "-preset", "ultrafast",
        "-x265-params", "log-level=error", "-tag:v", "hvc1", "-pix_fmt", "yuv420p", source,
    )  # fmt: skip
    video = await desk.video(happened(clip.camera_id, at), clip)
    (picture,) = probe(video.path)
    assert (picture["codec_name"], picture["width"], picture["r_frame_rate"]) == ("h264", 640, "15/1")


async def test_what_can_not_be_prepared_is_not_sent(desk, footage):
    at = START + timedelta(seconds=8)
    clip = clip_at(desk, footage, at)
    event = happened(clip.camera_id, at, box=BOX)
    (desk.folder(clip) / "photo.jpg").write_bytes(b"lixo")
    assert await desk.scene(event, clip) is None
    (desk.folder(clip) / "video.mp4").unlink()
    (desk.folder(clip) / "video.mp4").write_bytes(b"lixo")
    assert await desk.video(event, clip) is None
    assert [*desk.work.glob(".*")] == []


async def test_a_picture_of_now(desk):
    takes = []

    async def take() -> bytes:
        takes.append(1)
        return b"foto"

    async def unreachable() -> bytes:
        raise CameraUnreachableError("timeout", "A câmera não respondeu.")

    assert (await desk.live("1", take)).read_bytes() == b"foto"
    assert await desk.live("1", take) == desk.work / "1.jpg"
    assert len(takes) == 1
    assert await desk.live("2", unreachable) is None


async def test_old_files_leave_the_memory_of_the_server(desk, monkeypatch):
    desk.work.mkdir(parents=True)
    for number in range(6):
        file = desk.work / f"{number}.mp4"
        file.write_bytes(b"x" * 1000)
        os.utime(file, (time.time() - number * 60,) * 2)
    os.utime(desk.work / "0.mp4", (time.time() - 7200,) * 2)
    monkeypatch.setattr(media, "_MOST_BYTES", 3500)
    desk.tidy()
    assert sorted(file.name for file in desk.work.iterdir()) == ["1.mp4", "2.mp4", "3.mp4"]
    desk.clear()
    assert not desk.work.exists()
