"""Очередь публикаций: слоты из расписания + правило "одна тема не подряд".

Слот занят, если на его день на YouTube уже запланирован ролик: в день с одним слотом —
один ролик, с двумя — два. Так ролик, загруженный вне очереди, не оставляет дыр в расписании.
"""
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .checks import Issue
from .config import Config
from .library import Video
from .state import State, Upload

# YouTube должен успеть обработать ролик до выхода, поэтому ближайший слот — не раньше чем через час.
MIN_LEAD = timedelta(hours=1)


@dataclass
class QueueItem:
    video: Video
    status: str                  # uploaded | planned | blocked | skipped
    publish_at: datetime | None
    issues: list[Issue] = field(default_factory=list)
    video_id: str | None = None
    record: Upload | None = None  # запись state.json для загруженных

    @property
    def has_errors(self) -> bool:
        return any(i.level == "error" for i in self.issues)


def iter_slots(cfg: Config, after: datetime) -> Iterator[datetime]:
    """Слоты расписания строго после after, по порядку, без конца."""
    tz = ZoneInfo(cfg.timezone)
    after = after.astimezone(tz)
    day = after.date()
    if cfg.start_date:
        day = max(day, date.fromisoformat(cfg.start_date))
    while True:
        for slot in cfg.slots:
            if day.weekday() != slot.weekday:
                continue
            hh, mm = (int(x) for x in slot.time.split(":"))
            moment = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if moment > after:
                yield moment
        day += timedelta(days=1)


def next_slots(cfg: Config, after: datetime, count: int) -> list[datetime]:
    """count ближайших слотов расписания строго после after."""
    slots = iter_slots(cfg, after)
    return [next(slots) for _ in range(count)]


def free_slots(cfg: Config, after: datetime, count: int, scheduled: list[datetime]) -> list[datetime]:
    """count ближайших слотов, не занятых роликами, уже запланированными на YouTube."""
    if count <= 0:
        return []
    tz = ZoneInfo(cfg.timezone)
    busy = Counter(d.astimezone(tz).date() for d in scheduled)
    used: Counter = Counter()
    result = []
    for s in iter_slots(cfg, after):
        d = s.date()
        if used[d] < busy[d]:
            used[d] += 1
            continue
        result.append(s)
        if len(result) == count:
            return result


def rotate(videos: list[Video], prev_topic: str = "") -> list[Video]:
    """Порядок папок сохраняется, но ролик с той же темой, что предыдущий, уступает место следующему."""
    remaining, ordered = list(videos), []
    while remaining:
        pick = next((v for v in remaining if not v.topic or v.topic != prev_topic), remaining[0])
        remaining.remove(pick)
        ordered.append(pick)
        prev_topic = pick.topic
    return ordered


def build_queue(videos: list[Video], issues: dict[str, list[Issue]], state: State,
                cfg: Config, now: datetime) -> list[QueueItem]:
    uploaded, pending, blocked, skipped = [], [], [], []
    for v in videos:
        rec = state.uploaded.get(v.key)
        if rec:
            uploaded.append(QueueItem(v, "uploaded", datetime.fromisoformat(rec.publish_at),
                                      issues.get(v.key, []), rec.video_id, rec))
        elif v.key in state.skipped:
            skipped.append(QueueItem(v, "skipped", None, issues.get(v.key, [])))
        elif any(i.level == "error" for i in issues.get(v.key, [])):
            blocked.append(QueueItem(v, "blocked", None, issues[v.key]))
        else:
            pending.append(v)

    uploaded.sort(key=lambda i: i.publish_at)
    prev_topic = uploaded[-1].video.topic if uploaded else ""
    today = now.astimezone(ZoneInfo(cfg.timezone)).date()
    # и уже вышедшие сегодня: в день с одним слотом второй ролик не ставим
    scheduled = [i.publish_at for i in uploaded if i.publish_at.astimezone(ZoneInfo(cfg.timezone)).date() >= today]

    ordered = rotate(pending, prev_topic)
    slots = free_slots(cfg, now + MIN_LEAD, len(ordered), scheduled)
    planned = [QueueItem(v, "planned", s, issues.get(v.key, [])) for v, s in zip(ordered, slots)]
    return uploaded + planned + blocked + skipped
