"""Статистика канала и роликов: stats.json.

Пишется при обновлении с YouTube, читается страницей — сама страница к YouTube не ходит.

channel   — подписчики, просмотры и число роликов канала (YouTube Data API);
videos    — просмотры, лайки, комментарии каждого ролика; досмотр — из YouTube Analytics API;
history   — просмотры роликов на каждый день обновления: из них строится рост;
channel_history — подписчики и просмотры канала на каждый день обновления;
daily     — просмотры канала по дням (YouTube Analytics API);
analytics — доступна ли аналитика: ok | no_scope | disabled | error.
"""
import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

HISTORY_DAYS = 400


@dataclass
class VideoStats:
    views: int = 0
    likes: int = 0
    comments: int = 0
    duration: int = 0                   # секунды
    avg_view_pct: float | None = None   # средний досмотр, % длины ролика (у Shorts бывает больше 100)
    avg_view_sec: float | None = None   # средняя длительность просмотра, секунды
    minutes: float | None = None        # время просмотра, минуты

    @property
    def engagement(self) -> float | None:
        """Вовлечённость: (лайки + комментарии) / просмотры."""
        return (self.likes + self.comments) / self.views if self.views else None


class Stats:
    def __init__(self, path: Path):
        self.path = path
        raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        names = {f.name for f in fields(VideoStats)}
        self.fetched_at: str | None = raw.get("fetched_at")
        self.demo: bool = raw.get("demo", False)
        self.channel: dict = raw.get("channel", {})
        self.videos: dict[str, VideoStats] = {
            vid: VideoStats(**{k: v for k, v in s.items() if k in names})
            for vid, s in raw.get("videos", {}).items()
        }
        self.history: dict[str, dict[str, int]] = raw.get("history", {})
        self.channel_history: dict[str, dict] = raw.get("channel_history", {})
        self.daily: list[dict] = raw.get("daily", [])
        self.analytics: dict = raw.get("analytics", {"status": "unknown", "note": ""})

    @property
    def has_data(self) -> bool:
        return bool(self.fetched_at)

    def remember_day(self, day: str) -> None:
        """Снимок просмотров на день обновления; старше HISTORY_DAYS — удаляется."""
        self.history[day] = {vid: s.views for vid, s in self.videos.items()}
        self.channel_history[day] = {k: self.channel.get(k, 0) for k in ("subscribers", "views", "videos")}
        for book in (self.history, self.channel_history):
            for old in sorted(book)[:-HISTORY_DAYS]:
                del book[old]

    def growth(self, video_id: str) -> list[tuple[str, int]]:
        """Просмотры ролика по дням обновлений."""
        return [(day, snap[video_id]) for day, snap in sorted(self.history.items()) if video_id in snap]

    def save(self) -> None:
        data = {
            "fetched_at": self.fetched_at,
            "demo": self.demo,
            "channel": self.channel,
            "videos": {vid: asdict(s) for vid, s in self.videos.items()},
            "history": self.history,
            "channel_history": self.channel_history,
            "daily": self.daily,
            "analytics": self.analytics,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
