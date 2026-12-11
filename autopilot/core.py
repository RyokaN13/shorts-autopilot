"""Общий сценарий для страницы и командной строки: собрать очередь, пробный прогон, загрузка."""
from dataclasses import dataclass
from datetime import datetime, timezone

from . import youtube
from .checks import Issue, check_all
from .config import Config
from .library import Video, scan
from .planner import QueueItem, build_queue
from .state import State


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
