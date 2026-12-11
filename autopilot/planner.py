"""Очередь публикаций: слоты из расписания + правило "одна тема не подряд"."""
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


def next_slots(cfg: Config, after: datetime, count: int) -> list[datetime]:
    """count ближайших слотов расписания строго после after."""
    tz = ZoneInfo(cfg.timezone)
    after = after.astimezone(tz)
    day = after.date()
    if cfg.start_date:
        day = max(day, date.fromisoformat(cfg.start_date))
    result: list[datetime] = []
    while len(result) < count:
        for slot in cfg.slots:
            if day.weekday() != slot.weekday:
                continue
            hh, mm = (int(x) for x in slot.time.split(":"))
            moment = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if moment > after:
                result.append(moment)
        day += timedelta(days=1)
    return result[:count]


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
    after = now + MIN_LEAD
    prev_topic = ""
    if uploaded:
        after = max(after, uploaded[-1].publish_at)
        prev_topic = uploaded[-1].video.topic

    ordered = rotate(pending, prev_topic)
    slots = next_slots(cfg, after, len(ordered))
    planned = [QueueItem(v, "planned", s, issues.get(v.key, [])) for v, s in zip(ordered, slots)]
    return uploaded + planned + blocked + skipped
