"""Общий сценарий для страницы и командной строки: собрать очередь, пробный прогон, загрузка."""
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import youtube
from .checks import Issue, check_all
from .config import Config
from .library import Video, scan
from .planner import QueueItem, build_queue
from .state import State, utcnow
from .stats import Stats, VideoStats


@dataclass
class Snapshot:
    cfg: Config
    videos: list[Video]
    issues: dict[str, list[Issue]]
    state: State
    queue: list[QueueItem]
    now: datetime

    @property
    def planned(self) -> list[QueueItem]:
        return [i for i in self.queue if i.status == "planned"]

    def count(self, status: str) -> int:
        return sum(i.status == status for i in self.queue)


def snapshot(cfg: Config, now: datetime | None = None, use_probe: bool = True) -> Snapshot:
    now = now or datetime.now(timezone.utc)
    videos = scan(cfg.library)
    issues = check_all(videos, use_probe)
    state = State(cfg.state_file)
    return Snapshot(cfg, videos, issues, state, build_queue(videos, issues, state, cfg, now), now)


def dry_run(snap: Snapshot, n: int) -> list[tuple[QueueItem, dict]]:
    """Что ушло бы на YouTube при загрузке n роликов — без единого запроса к API."""
    return [(item, youtube.build_body(item.video, item.publish_at, snap.cfg)) for item in snap.planned[:n]]


def upload_next(cfg: Config, n: int, interactive: bool = True) -> list[dict]:
    """Загружает n ближайших роликов очереди. После каждого — запись в state.json."""
    snap = snapshot(cfg)
    batch = snap.planned[:n]
    if not batch:
        return []
    creds = youtube.credentials(cfg.secrets_dir, interactive)
    results = []
    for item in batch:
        body = youtube.build_body(item.video, item.publish_at, cfg)
        try:
            video_id = youtube.upload(creds, item.video, body)
        except Exception as exc:  # ошибка одного ролика не теряет уже загруженные
            results.append({"key": item.video.key, "title": item.video.title, "error": str(exc)})
            break
        snap.state.record(item.video.key, video_id, item.video.title, item.publish_at)
        results.append({"key": item.video.key, "title": item.video.title,
                        "video_id": video_id, "publish_at": item.publish_at.isoformat()})
    return results


def norm_title(title: str) -> str:
    """Название для сравнения: без хештегов, кавычек, лишних пробелов и регистра.
    Хештеги часто дописывают к названию прямо на YouTube — на совпадение они не влияют."""
    title = re.sub(r"#\w+", " ", title)
    return re.sub(r'[\s"«»“”„]+', " ", title).strip().casefold()


def match_channel(videos: list[Video], channel: list[dict]) -> tuple[list[tuple[Video, dict]], list[dict]]:
    """Пары "ролик библиотеки — ролик канала" по названию и ролики канала без пары."""
    by_title: dict[str, dict] = {}
    for c in channel:  # в плейлисте загрузок новые идут первыми — при повторах берётся последняя загрузка
        by_title.setdefault(norm_title(c["title"]), c)
    pairs, used = [], set()
    for v in videos:
        c = by_title.get(norm_title(v.title)) if v.title else None
        if c and c["id"] not in used:
            pairs.append((v, c))
            used.add(c["id"])
    return pairs, [c for c in channel if c["id"] not in used]


def sync(cfg: Config, interactive: bool = True, open_browser: bool = True) -> dict:
    """Сверка с каналом: ролики, которые уже есть на YouTube, отмечаются в state.json
    и больше не попадут в очередь загрузки. Сам канал не меняется."""
    snap = snapshot(cfg, use_probe=False)
    creds = youtube.credentials(cfg.secrets_dir, interactive, open_browser)
    info, channel = youtube.channel_videos(creds)
    channel_name = info.get("title", "")
    pairs, rest = match_channel(snap.videos, channel)
    tz = ZoneInfo(cfg.timezone)
    updated = 0
    for v, c in pairs:
        old = snap.state.uploaded.get(v.key)
        if old and old.video_id == c["id"] and old.privacy == c["privacy"]:
            continue
        when = datetime.fromisoformat(c["when"].replace("Z", "+00:00")) if c["when"] else snap.now
        snap.state.record(v.key, c["id"], c["title"], when.astimezone(tz),
                          source=old.source if old else "channel", privacy=c["privacy"], save=False)
        updated += 1
    stats = Stats(cfg.stats_file)
    old_stats = stats.videos
    stats.fetched_at, stats.demo, stats.channel = utcnow(), False, info
    stats.videos = {c["id"]: VideoStats(views=c["views"], likes=c["likes"], comments=c["comments"],
                                        duration=c["duration"]) for c in channel}
    for vid, s_ in stats.videos.items():  # досмотр из прошлого обновления не теряется
        prev = old_stats.get(vid)
        if prev:
            s_.avg_view_pct, s_.avg_view_sec, s_.minutes = prev.avg_view_pct, prev.avg_view_sec, prev.minutes
    stats.remember_day(datetime.now(tz).date().isoformat())
    stats.save()
    snap.state.meta["last_sync"] = utcnow()
    snap.state.log("sync", f"Обновлено с YouTube: на канале {len(channel)}, совпало {len(pairs)}")
    snap.state.save()
    return {
        "channel": channel_name,
        "on_channel": len(channel),
        "matched": len(pairs),
        "updated": updated,
        "not_in_library": [c["title"] for c in rest],
        "not_on_channel": len(snap.videos) - len(pairs),
    }


def skip(cfg: Config, key: str, reason: str = "") -> None:
    """Не выкладывать ролик: он уходит из очереди, файлы остаются на месте."""
    state = State(cfg.state_file)
    if key not in {v.key for v in scan(cfg.library)}:
        raise KeyError(f"нет ролика {key} в библиотеке")
    if key in state.uploaded:
        raise ValueError(f"{key} уже на YouTube — убрать его можно только в YouTube Studio")
    state.skip(key, reason)
    state.log("skip", f"Не выкладывать: {key}" + (f" — {reason}" if reason else ""))
    state.save()


def unskip(cfg: Config, key: str) -> None:
    state = State(cfg.state_file)
    state.unskip(key)
    state.log("skip", f"Вернули в очередь: {key}")
    state.save()
