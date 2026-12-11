"""Состояние сервиса: state.json.

uploaded — что уже на YouTube (по нему ролик не уйдёт дважды);
skipped  — ролики, которые решили не выкладывать;
meta     — время последнего обновления с YouTube и запуска автопилота;
events   — журнал: загрузки, обновления, исключения, ошибки.
"""
import json
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

EVENTS_MAX = 300


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Upload:
    video_id: str
    title: str
    publish_at: str   # ISO 8601 с часовым поясом
    uploaded_at: str  # когда запись появилась в state.json
    source: str = "autopilot"  # autopilot — загрузил сервис, channel — найден на канале при обновлении
    privacy: str = "private"   # private / unlisted / public на момент последнего обновления


@dataclass
class Skip:
    reason: str
    at: str


def _load(cls, raw: dict):
    """Лишние поля из файлов будущих версий не ломают чтение."""
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in raw.items() if k in names})


class State:
    def __init__(self, path: Path):
        self.path = path
        self.uploaded: dict[str, Upload] = {}
        self.skipped: dict[str, Skip] = {}
        self.meta: dict[str, str] = {}
        self.events: list[dict] = []
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.uploaded = {k: _load(Upload, v) for k, v in raw.get("uploaded", {}).items()}
            self.skipped = {k: _load(Skip, v) for k, v in raw.get("skipped", {}).items()}
            self.meta = raw.get("meta", {})
            self.events = raw.get("events", [])

    def record(self, key: str, video_id: str, title: str, publish_at: datetime,
               source: str = "autopilot", privacy: str = "private", save: bool = True) -> Upload:
        up = Upload(
            video_id=video_id,
            title=title,
            publish_at=publish_at.isoformat(),
            uploaded_at=utcnow(),
            source=source,
            privacy=privacy,
        )
        self.uploaded[key] = up
        if save:
            self.save()
        return up

    def skip(self, key: str, reason: str = "") -> None:
        self.skipped[key] = Skip(reason=reason.strip(), at=utcnow())

    def unskip(self, key: str) -> None:
        self.skipped.pop(key, None)

    def log(self, kind: str, text: str) -> None:
        """kind: upload | sync | skip | autopilot | error."""
        self.events.insert(0, {"at": utcnow(), "kind": kind, "text": text})
        del self.events[EVENTS_MAX:]

    def save(self) -> None:
        """Пишем во временный файл и подменяем: обрыв не оставит битый state.json."""
        data = {
            "uploaded": {k: asdict(v) for k, v in self.uploaded.items()},
            "skipped": {k: asdict(v) for k, v in self.skipped.items()},
            "meta": self.meta,
            "events": self.events,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
