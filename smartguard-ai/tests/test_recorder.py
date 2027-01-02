"""Gravador: nomes de arquivo, horários, emendas, captura e lista de reprodução. Não usa banco nem Redis."""

import asyncio
import os
import shutil
import subprocess
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise

import pytest

from backend.cameras import options
from backend.database.models import Camera
from backend.recorder import mpegts
from backend.recorder.capture import (
    FIRST_FRAME_TIME,
    Capture,
    OpenFolder,
    Plan,
    command,
    explain,
    opened_at,
    rescue,
    rtsp_input,
)  # fmt: skip
from backend.recorder.clips import arrange, gaps, offset_of
from backend.recorder.files import (
    Segment,
    cover,
    days_on_disk,
    from_seconds,
    open_pieces,
    parse,
    scan_day,
    spans,
)
from backend.recorder.policy import EVENT_BUFFER, CameraRecording, RecordingSettings, effective
from backend.recorder.storage import purgeable
from backend.recorder.timeline import day_bounds, hls
from tests.media import record

CAMERA = uuid.UUID("01a2cdfb-cced-74f3-a2e5-582d3bfdf32e")
NOON = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="precisa do FFmpeg")


def at(seconds: float, length: float = 10, camera: uuid.UUID = CAMERA) -> Segment:
    return Segment(camera, NOON + timedelta(seconds=seconds), round(length * 1000), 1000)


# ---------------------------------------------------------------- nomes


def test_the_file_name_is_enough_to_rebuild_the_index():
    segment = Segment(CAMERA, datetime(2026, 5, 10, 2, 34, 9, 87_000, tzinfo=UTC), 9_998)
    assert str(segment.path) == f"recordings/{CAMERA}/2026-05-10/02/023409087-9998.ts"
    assert parse(CAMERA, "2026-05-10", segment.path.name) == segment.key
    # O horário local não interfere no nome.
    local = Segment(
        CAMERA, segment.started_at.astimezone(day_bounds(date(2026, 5, 10), "Asia/Tokyo")[0].tzinfo), 9_998
    )
    assert local.path == segment.path


@pytest.mark.parametrize(
    ("day", "name"),
    [
        ("2026-05-10", "../../etc/passwd"), ("2026-05-10", "023409087-0.ts"), ("2026-05-10", "253409087-10.ts"),
        ("2026-13-10", "023409087-10.ts"), ("..", "023409087-10.ts"), ("2026-05-10", "023409087-10.ts.part"),
        ("2026-05-10", "02340908-10.ts"), ("2026-05-10", "０２3409087-10.ts\n"),
    ],
)  # fmt: skip
def test_strange_names_are_ignored(day, name):
    assert parse(CAMERA, day, name) is None


def test_disk_listing_finds_days_and_segments(tmp_path):
    for segment in (at(0), at(10), at(86_400)):
        (tmp_path / segment.path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / segment.path).write_bytes(b"x")
    (tmp_path / "recordings" / str(CAMERA) / "lost+found").mkdir()
    assert days_on_disk(tmp_path, CAMERA) == ["2026-05-11", "2026-05-10"]
    assert sorted(scan_day(tmp_path, CAMERA, "2026-05-10")) == [at(0).key, at(10).key]
    assert days_on_disk(tmp_path, uuid.uuid4()) == []


CLIP = f"clips/2026-05-10/{uuid.UUID(int=7)}"


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        (f"recordings/{CAMERA}", True), (CLIP, True),
        ("", False), ("recordings", False), ("recordings/.open", False), ("clips/2026-05-10", False),
        (f"recordings/{CAMERA}/2026-05-10", False), (f"recordings/../{CAMERA}", False),
        (f"/recordings/{CAMERA}", False), (f"snapshots/{CAMERA}", False), (f"{CLIP}\n", False),
    ],
)  # fmt: skip
def test_only_camera_and_clip_folders_can_be_purged(tmp_path, path, allowed):
    """Só a regra é testada aqui: nada é apagado."""
    assert purgeable(tmp_path, path) == (tmp_path / path if allowed else None)


def test_a_shortcut_is_never_purged(tmp_path):
    (tmp_path / "recordings").mkdir()
    (tmp_path / "outra").mkdir()
    (tmp_path / "recordings" / str(CAMERA)).symlink_to(tmp_path / "outra")
    assert purgeable(tmp_path, f"recordings/{CAMERA}") is None


# ---------------------------------------------------------------- sequência


def test_cover_drops_what_a_second_recorder_repeated():
    # Atualização: o gravador novo (fora de fase) grava junto com o antigo por alguns segundos.
    old, new = [at(0), at(10), at(20)], [at(13), at(23), at(33)]
    assert [s.started_at for s in cover(sorted(old + new, key=lambda s: s.key))] == [
        at(0).started_at, at(10).started_at, at(20).started_at, at(23).started_at, at(33).started_at,
    ]  # fmt: skip
    # Mesma fase: um pedaço de cada instante basta.
    twice = sorted([at(0), at(0, 9.99), at(10), at(10, 9.99)], key=lambda s: s.key)
    assert [s.key for s in cover(twice)] == [at(0).key, at(10).key]


def test_cover_and_spans_keep_the_gaps():
    pieces = [at(0), at(10), at(60), at(70)]
    assert cover(pieces) == pieces
    assert [(s.started_at, s.ended_at) for s in spans(pieces)] == [
        (at(0).started_at, at(10).ended_at),
        (at(60).started_at, at(70).ended_at),
    ]
    assert cover([]) == [] and spans([]) == []


def test_playlist_tells_the_real_time_and_the_gaps():
    text = hls([at(0, 9.998), at(10), at(60, 4.2)], "/x/")
    lines = text.splitlines()
    assert lines[0] == "#EXTM3U" and lines[-1] == "#EXT-X-ENDLIST"
    assert "#EXT-X-TARGETDURATION:10" in lines
    assert lines.count("#EXT-X-DISCONTINUITY") == 1
    assert lines[lines.index("#EXT-X-DISCONTINUITY") + 1] == "#EXT-X-PROGRAM-DATE-TIME:2026-05-10T12:01:00.000Z"
    assert "#EXTINF:4.200," in lines and "/x/2026-05-10/12/120100000-4200.ts" in lines


def test_a_day_follows_the_local_clock():
    start, end = day_bounds(date(2026, 5, 10), "America/Sao_Paulo")
    assert (start.isoformat(), end.isoformat()) == ("2026-05-10T03:00:00+00:00", "2026-05-11T03:00:00+00:00")
    start, end = day_bounds(date(2026, 3, 29), "Europe/Lisbon")
    assert end - start == timedelta(hours=23)


# ---------------------------------------------------------------- regras


def _camera(**recording) -> Camera:
    return Camera(name="Portão", streams={}, options={"recording": recording} if recording else {})


def test_each_camera_can_differ_from_the_default():
    defaults = RecordingSettings()
    plain = effective(_camera(), defaults)
    assert (plain.mode, plain.keep.days, plain.pre.seconds, plain.post.seconds) == ("continuous", 15, 15, 45)
    own = effective(_camera(retention_days=3, pre_seconds=0, post_seconds=90), defaults)
    assert (own.keep.days, own.pre.seconds, own.post.seconds) == (3, 0, 90)
    assert effective(_camera(mode="events"), defaults).keep == EVENT_BUFFER
    assert not plain.audio  # conversas só são gravadas se alguém pedir


def test_options_survive_other_versions_and_store_only_differences():
    # Um campo que deixou de existir e um valor inválido não derrubam a gravação.
    odd = _camera(retention_days=7, pre_seconds=99_999, campo_antigo=1)
    read = options.read(odd, "recording", CameraRecording)
    assert (read.retention_days, read.pre_seconds) == (7, None)
    camera = _camera(retention_days=7)
    options.write(camera, "recording", CameraRecording(post_seconds=60))
    assert camera.options == {"recording": {"post_seconds": 60}}
    options.write(camera, "recording", CameraRecording())
    assert camera.options == {}


def test_warning_must_come_before_the_limit():
    with pytest.raises(ValueError, match="aviso precisa vir antes"):
        RecordingSettings(warn_percent=95, limit_percent=90)


# ---------------------------------------------------------------- horários dentro do arquivo


def test_clock_that_wraps_every_26_hours():
    epoch = 1_798_752_274.5
    inside = epoch % mpegts.WRAP_SECONDS
    for error in (-3600, 0, 40_000):
        assert mpegts.unwrap(inside, epoch + error) == pytest.approx(epoch)


@needs_ffmpeg
def test_reads_when_the_video_begins_and_ends(tmp_path):
    (first, *_, last) = record(tmp_path, CAMERA, NOON, 6)
    start, end = mpegts.period(tmp_path / first.path, NOON.timestamp() + 500)
    assert (from_seconds(start), round(end - start, 2)) == (NOON, 2.0)
    assert from_seconds(mpegts.period(tmp_path / last.path, NOON.timestamp())[1]) == NOON + timedelta(seconds=6)
    path = tmp_path / first.path
    assert mpegts.keyframe_before(path, 1.7) == pytest.approx(1.0)
    assert mpegts.keyframe_before(path, 0.4) == 0
    frames = list(mpegts.video_frames(path.read_bytes()))
    assert len(frames) == 20 and sum(key for _, key in frames) == 2


@needs_ffmpeg
def test_a_file_cut_by_a_power_failure_is_still_used(tmp_path):
    (segment, *_) = record(tmp_path, CAMERA, NOON, 2)
    whole = (tmp_path / segment.path).read_bytes()
    broken = tmp_path / "20260510T120000Z.ts"
    broken.write_bytes(whole[: len(whole) * 6 // 10 + 55])
    # O horário de dentro do vídeo se repete a cada 26 horas. A data do arquivo diz qual das voltas é.
    os.utime(broken, (NOON.timestamp() + 1, NOON.timestamp() + 1))
    found = rescue(tmp_path, CAMERA, broken)
    assert found.started_at == NOON and 700 <= found.duration_ms <= 1700
    assert (tmp_path / found.path).exists() and not broken.exists()


# Às vezes o primeiro quadro de uma conexão RTSP chega sem horário. Imita isso em um vídeo pronto.
NO_FIRST_TIME = "setts=pts='if(eq(N,0),NOPTS,PTS)':dts='if(eq(N,0),0,DTS)'"


def copy_with(source, target, filters):
    subprocess.run(
        [
            "ffmpeg", "-v", "fatal", "-copyts", "-i", str(source), "-c", "copy", "-bsf:v", filters,
            "-muxdelay", "0", "-muxpreload", "0", "-f", "mpegts", str(target),
        ],
        check=True,
    )  # fmt: skip


@needs_ffmpeg
def test_first_frame_without_time_gets_the_time_of_the_next(tmp_path):
    (segment, *_) = record(tmp_path, CAMERA, NOON, 2)
    fixed = tmp_path / "20260510T120000Z.ts"
    copy_with(tmp_path / segment.path, fixed, f"{NO_FIRST_TIME},{FIRST_FRAME_TIME}")
    frames = [
        round(at - NOON.timestamp() % mpegts.WRAP_SECONDS, 3) for at, _ in mpegts.video_frames(fixed.read_bytes())
    ]
    assert len(frames) == 20 and frames[:4] == pytest.approx([0.067, 0.1, 0.2, 0.3], abs=0.002)
    # Um vídeo normal não muda.
    same = tmp_path / "same.ts"
    copy_with(tmp_path / segment.path, same, FIRST_FRAME_TIME)
    times = [at for at, _ in mpegts.video_frames(same.read_bytes())]
    assert times == [at for at, _ in mpegts.video_frames((tmp_path / segment.path).read_bytes())]


@needs_ffmpeg
def test_copying_keeps_the_time_of_each_frame(tmp_path):
    """O filtro do primeiro quadro não pode arredondar os horários para a cadência nominal da câmera."""
    (segment, *_) = record(tmp_path, CAMERA, NOON, 2)
    uneven, out = tmp_path / "uneven.ts", tmp_path / "out"
    copy_with(tmp_path / segment.path, uneven, "setts=ts='PTS+mod(N*N*777,2500)'")
    out.mkdir()
    subprocess.run(command(Plan(CAMERA, ("-i", str(uneven))), out), check=True, stdout=subprocess.DEVNULL)
    (copied,) = out.glob("*.ts")
    expected = [at for at, _ in mpegts.video_frames(uneven.read_bytes())]
    assert len({round(b - a, 4) for a, b in pairwise(expected)}) > 2
    assert [at for at, _ in mpegts.video_frames(copied.read_bytes())] == expected


@needs_ffmpeg
def test_a_wrong_time_in_the_first_frame_does_not_lose_the_file(tmp_path):
    (segment, *_) = record(tmp_path, CAMERA, NOON, 2)
    broken = tmp_path / "20260510T120000Z.ts"
    copy_with(tmp_path / segment.path, broken, NO_FIRST_TIME)
    assert next(mpegts.video_frames(broken.read_bytes()))[0] == 0  # é este o defeito
    os.utime(broken, (NOON.timestamp() + 2, NOON.timestamp() + 2))
    found = rescue(tmp_path, CAMERA, broken)
    assert found.started_at == NOON + timedelta(milliseconds=100) and found.duration_ms == 1900


def test_the_file_name_tells_when_it_was_opened(tmp_path):
    assert opened_at(tmp_path / "20260510T120000Z.ts") == NOON.timestamp()


def test_garbage_is_discarded(tmp_path):
    junk = tmp_path / "20260510T120000Z.ts"
    junk.write_bytes(b"\x00" * 5000)
    assert rescue(tmp_path, CAMERA, junk) is None and not junk.exists()


# ---------------------------------------------------------------- captura


def test_command_copies_the_video_and_leaves_sound_out(tmp_path):
    line = command(Plan(CAMERA, rtsp_input("rtsp://go2rtc:8554/x", audio=False)), tmp_path)
    assert "rtsp://go2rtc:8554/x?video" in line and "-an" in line
    assert line[line.index("-c:v") + 1] == "copy" and line[line.index("-bsf:v") + 1] == FIRST_FRAME_TIME
    spoken = command(Plan(CAMERA, rtsp_input("rtsp://go2rtc:8554/x", audio=True), audio=True), tmp_path)
    assert "rtsp://go2rtc:8554/x?video&audio" in spoken and "aac" in spoken
    old = command(Plan(CAMERA, (), convert=True), tmp_path)
    assert old[old.index("-c:v") + 1] == "libx264"


# "realtime" segura a fonte no ritmo de uma câmera; sem ele, ela geraria quadros o mais rápido possível.
LIVE = (
    "-f", "lavfi", "-use_wallclock_as_timestamps", "1", "-i", "testsrc2=size=160x120:rate=10,realtime",
)  # fmt: skip


@needs_ffmpeg
async def test_records_without_gaps_and_closes_the_last_piece(tmp_path):
    folder, got = OpenFolder(tmp_path), []
    capture = Capture(Plan(CAMERA, LIVE, convert=True), "Teste", folder, got.append, seconds=2)
    capture.allowed.set()
    began = time.time()
    await asyncio.sleep(6.5)
    capture.refresh()
    assert capture.public()["state"] == "recording"
    # A foto de um acontecimento sai do arquivo que ainda está sendo escrito: ele precisa ser achado só pela câmera.
    (writing, *_) = open_pieces(tmp_path, CAMERA)
    assert writing.parent == capture.folder
    assert open_pieces(tmp_path, uuid.uuid4()) == []
    await capture.stop()
    ended = time.time()
    folder.close()
    assert len(got) >= 2
    assert all(b.started_at == a.ended_at for a, b in pairwise(got))
    # Os horários são os do relógio do servidor, e o pedaço que estava aberto não se perdeu.
    assert began - 0.2 < got[0].started_at.timestamp() < began + 2.5
    assert ended - 1.5 < got[-1].ended_at.timestamp() < ended + 0.3
    assert all((tmp_path / s.path).stat().st_size == s.size for s in got)
    assert list((tmp_path / "recordings" / ".open").iterdir()) == []


@needs_ffmpeg
async def test_restarts_by_itself_and_keeps_what_was_open(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.recorder.capture.RETRY_SECONDS", (0.1,))
    folder, got = OpenFolder(tmp_path), []
    capture = Capture(Plan(CAMERA, LIVE, convert=True), "Teste", folder, got.append, seconds=30)
    capture.allowed.set()
    await asyncio.sleep(3)
    capture._process.kill()  # como se o sistema tivesse matado o FFmpeg
    await asyncio.sleep(3)
    assert len(got) == 1 and got[0].duration_ms > 1000
    assert capture.state in ("starting", "recording") and capture._process is not None
    await capture.stop()
    folder.close()
    assert len(got) == 2


async def test_waits_for_permission_and_reports_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.recorder.capture.RETRY_SECONDS", (0.05,))
    calls = []

    async def failing(self):
        calls.append(1)
        self.allowed.clear()
        return "senha recusada"

    monkeypatch.setattr(Capture, "_record", failing)
    folder = OpenFolder(tmp_path)
    capture = Capture(Plan(CAMERA, ()), "Teste", folder, print)
    await asyncio.sleep(0.05)
    assert not calls  # a câmera não respondeu ainda: insistir com senha errada bloquearia o acesso
    capture.allowed.set()
    await asyncio.sleep(0.2)
    assert len(calls) == 1 and capture.public()["detail"] == "A câmera está sem conexão."
    await capture.stop()
    folder.close()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ("[out#0/segment @ 0x55] Error writing trailer: No space left on device", "O disco está cheio."),
        ("Error opening input files: Connection refused", "A central de vídeo não está respondendo."),
        ("Error opening input files: Server returned 404 Not Found", "A câmera não entregou vídeo."),
        ("Error opening input files: Connection timed out", "A câmera parou de enviar vídeo."),
        ("Conversion failed!", "A gravação foi interrompida e vai recomeçar."),
    ],
)
def test_the_reason_is_told_in_plain_words(error, message):
    assert explain(error) == message


@needs_ffmpeg
async def test_a_camera_without_video_shows_the_reason(tmp_path):
    folder = OpenFolder(tmp_path)
    capture = Capture(Plan(CAMERA, rtsp_input("rtsp://127.0.0.1:9/x", audio=False)), "Teste", folder, print)
    capture.allowed.set()
    await asyncio.sleep(1)
    assert capture.public()["state"] == "waiting"
    assert capture.public()["detail"] == "A central de vídeo não está respondendo."
    await capture.stop()
    folder.close()


def test_only_abandoned_pieces_are_collected(tmp_path):
    other = OpenFolder(tmp_path)
    (other.path / f"{CAMERA}_abc").mkdir()
    (other.path / f"{CAMERA}_abc" / "20260510T120000Z.ts").write_bytes(b"\x00" * 100)
    mine = OpenFolder(tmp_path)
    assert mine.rescue_abandoned() == [] and other.path.exists()  # o outro gravador está vivo
    os.close(other._lock)  # o sistema solta a trava quando o processo morre
    assert mine.rescue_abandoned() == [] and not other.path.exists()
    mine.close()


# ---------------------------------------------------------------- montagem do clipe


@needs_ffmpeg
def test_the_clip_starts_at_the_keyframe_before(tmp_path):
    segments = record(tmp_path, CAMERA, NOON, 10)
    start, end = NOON + timedelta(seconds=1.5), NOON + timedelta(seconds=7.3)
    pieces = arrange(segments[:4], start, end, tmp_path)
    assert pieces[0].starts == NOON + timedelta(seconds=1) and pieces[-1].ends == end
    assert gaps(pieces, start, end) == []
    assert offset_of(pieces, NOON + timedelta(seconds=5)) == pytest.approx(4)
    assert offset_of(pieces, NOON - timedelta(seconds=50)) == 0


@needs_ffmpeg
def test_missing_images_are_reported(tmp_path):
    segments = record(tmp_path, CAMERA, NOON, 10)
    pieces = arrange([segments[0], segments[4]], NOON, NOON + timedelta(seconds=30), tmp_path)
    missing = gaps(pieces, NOON, NOON + timedelta(seconds=30))
    assert [(round((a - NOON).total_seconds()), round((b - NOON).total_seconds())) for a, b in missing] == [
        (2, 8), (10, 30),
    ]  # fmt: skip
    # O instante pedido caiu na falha: usa a imagem mais próxima que existe.
    assert offset_of(pieces, NOON + timedelta(seconds=7)) == pytest.approx(2)


def test_ffmpeg_is_the_expected_family():
    if not shutil.which("ffmpeg"):
        pytest.skip("precisa do FFmpeg")
    version = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split()[2]
    assert int(version.split(".")[0].lstrip("n")) >= 6
