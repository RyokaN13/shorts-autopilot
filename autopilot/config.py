"""Настройки: --config / AUTOPILOT_CONFIG, иначе config.yaml рядом с проектом, иначе config.example.yaml (демо)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass
class Slot:
    weekday: int  # 0 = понедельник
    time: str     # "18:00"


@dataclass
class Config:
    path: Path
    channel: str
    library: Path
    state_file: Path
    secrets_dir: Path
    timezone: str
    slots: list[Slot]
    start_date: str | None
    category_id: str
    made_for_kids: bool
    default_tags: list[str] = field(default_factory=list)
    stats_file: Path | None = None   # статистика с YouTube; по умолчанию рядом с state_file
    cache_dir: Path = ROOT / ".cache"  # превью и результаты ffprobe
    days_ahead: int = 7              # автопилот держит загруженными ролики на столько дней вперёд
    demo: bool = False               # демо-настройки: обращения к YouTube выключены

    def __post_init__(self):
        if self.stats_file is None:
            self.stats_file = self.state_file.with_name("stats.json")


def _resolve(base: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (base / p).resolve()


def find(path: str | Path | None = None) -> Path:
    """Явный путь → AUTOPILOT_CONFIG → config.yaml → config.example.yaml (демо)."""
    path = path or os.environ.get("AUTOPILOT_CONFIG")
    if not path:
        own = ROOT / "config.yaml"
        return own if own.exists() else ROOT / "config.example.yaml"
    p = Path(path)
    if not p.is_absolute() and not p.exists():
        p = ROOT / p  # относительный путь — от текущей папки, иначе от корня проекта
    return p.resolve()


def load(path: str | Path | None = None) -> Config:
    path = find(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base = path.parent

    slots = []
    for s in raw.get("slots", []):
        day = str(s["day"]).lower()[:3]
        if day not in WEEKDAYS:
            raise ValueError(f"{path.name}: неизвестный день недели {s['day']!r}")
        slots.append(Slot(WEEKDAYS[day], str(s["time"])))
    if not slots:
        raise ValueError(f"{path.name}: не задано ни одного слота в slots")

    return Config(
        path=path,
        channel=raw.get("channel", "Мой канал"),
        library=_resolve(base, raw.get("library", "demo/library")),
        state_file=_resolve(base, raw.get("state_file", "state.json")),
        secrets_dir=_resolve(base, raw.get("secrets_dir", "secrets")),
        timezone=raw.get("timezone", "Europe/Moscow"),
        slots=sorted(slots, key=lambda s: (s.weekday, s.time)),
        start_date=str(raw["start_date"]) if raw.get("start_date") else None,
        category_id=str(raw.get("category_id", "22")),
        made_for_kids=bool(raw.get("made_for_kids", False)),
        default_tags=list(raw.get("default_tags", [])),
        stats_file=_resolve(base, raw["stats_file"]) if raw.get("stats_file") else None,
        cache_dir=_resolve(base, raw.get("cache_dir", ".cache")),
        days_ahead=int((raw.get("autopilot") or {}).get("days_ahead", 7)),
        demo=bool(raw.get("demo", False)),
    )
