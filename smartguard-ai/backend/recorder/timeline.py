"""Consultas da linha do tempo e lista de reprodução (HLS)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.recorder.files import JOIN, Segment, Span

# Uma consulta ao índice por dia encontrado, em vez de ler as milhares de linhas de cada dia.
_DAYS = text("""
    WITH RECURSIVE found AS (
        SELECT min(started_at) AS at FROM recordings WHERE camera_id = :camera_id
        UNION ALL
        SELECT (
            SELECT min(r.started_at) FROM recordings r WHERE r.camera_id = :camera_id
            AND r.started_at >= ((found.at AT TIME ZONE :zone)::date + 1)::timestamp AT TIME ZONE :zone
        ) FROM found WHERE found.at IS NOT NULL
    )
    SELECT (at AT TIME ZONE :zone)::date AS day FROM found WHERE at IS NOT NULL
""")

# Junta os pedaços vizinhos no próprio banco: um dia inteiro vira poucas linhas.
_SPANS = text("""
    WITH pieces AS (
        SELECT started_at, started_at + duration_ms * interval '1 millisecond' AS ended_at
        FROM recordings
        WHERE camera_id = :camera_id AND started_at < :until
          AND started_at > :since ::timestamptz - interval '5 minutes'
    ), marked AS (
        SELECT *, started_at > max(ended_at) OVER (
            ORDER BY started_at, ended_at ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) + interval '2 seconds' AS opens
        FROM pieces WHERE ended_at > :since
    ), grouped AS (
        SELECT *, count(*) FILTER (WHERE opens) OVER (ORDER BY started_at, ended_at) AS part FROM marked
    )
    SELECT min(started_at), max(ended_at) FROM grouped GROUP BY part ORDER BY 1
""")


async def recorded_days(session: AsyncSession, camera_id: uuid.UUID, zone: str) -> list[date]:
    return list(await session.scalars(_DAYS, {"camera_id": camera_id, "zone": zone}))


async def recorded_spans(
    session: AsyncSession, camera_id: uuid.UUID, since: datetime, until: datetime
) -> list[Span]:
    rows = await session.execute(_SPANS, {"camera_id": camera_id, "since": since, "until": until})
    return [Span(start, end) for start, end in rows]


@dataclass(frozen=True, slots=True)
class Playlist:
    text: str
    started_at: datetime
    ended_at: datetime


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def hls(segments: Sequence[Segment], base: str) -> str:
    """Lista de reprodução com o horário real de cada pedaço, para o painel mostrar e buscar por hora."""
    longest = max((s.duration_ms for s in segments), default=0)
    lines = [
        "#EXTM3U", "#EXT-X-VERSION:3", f"#EXT-X-TARGETDURATION:{-(-longest // 1000)}", "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]  # fmt: skip
    previous: Segment | None = None
    for segment in segments:
        if previous is not None and abs(segment.started_at - previous.ended_at) > JOIN:
            lines.append("#EXT-X-DISCONTINUITY")
        lines.append(f"#EXT-X-PROGRAM-DATE-TIME:{_stamp(segment.started_at)}")
        lines.append(f"#EXTINF:{segment.duration_ms / 1000:.3f},")
        lines.append(base + "/".join(segment.path.parts[2:]))
        previous = segment
    return "\n".join([*lines, "#EXT-X-ENDLIST", ""])


def day_bounds(day: date, zone: str) -> tuple[datetime, datetime]:
    """Início e fim do dia no fuso do local. Um dia de mudança de horário tem 23 ou 25 horas."""
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(zone)
    begin = datetime.combine(day, datetime.min.time(), tz)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tz)
    return begin.astimezone(UTC), end.astimezone(UTC)
