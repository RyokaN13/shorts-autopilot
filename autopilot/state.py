"""Что уже загружено: state.json. По нему ролик не уйдёт на YouTube дважды."""
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Upload:
    video_id: str
    title: str
    publish_at: str   # ISO 8601 с часовым поясом
    uploaded_at: str  # когда запись появилась в state.json
    source: str = "autopilot"  # autopilot — загрузил сервис, channel — найден на канале при сверке
    privacy: str = "private"   # private / unlisted / public на момент записи


class State:
    def __init__(self, path: Path):
        self.path = path
        self.uploaded: dict[str, Upload] = {}
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.uploaded = {k: Upload(**v) for k, v in raw.get("uploaded", {}).items()}

    def record(self, key: str, video_id: str, title: str, publish_at: datetime,
               source: str = "autopilot", privacy: str = "private", save: bool = True) -> Upload:
        up = Upload(
            video_id=video_id,
            title=title,
            publish_at=publish_at.isoformat(),
            uploaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            source=source,
            privacy=privacy,
        )
        self.uploaded[key] = up
        if save:
            self.save()
        return up

    def save(self) -> None:
        """Пишем во временный файл и подменяем: обрыв не оставит битый state.json."""
        data = {"uploaded": {k: asdict(v) for k, v in self.uploaded.items()}}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
