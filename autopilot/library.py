"""Библиотека роликов: одна подпапка — один ролик.

Внутри подпапки:
  *.mp4                      — сам ролик (ищется в папке и на уровень глубже, например renders/);
  title.txt                  — название (подходит и youtube-title.txt);
  description.txt            — описание (подходит и youtube-description.txt);
  topic.txt                  — тема для чередования, необязательно;
  tags.txt                   — теги через запятую или по строке, необязательно.
"""
from dataclasses import dataclass, field
from pathlib import Path

TITLE_FILES = ("title.txt", "youtube-title.txt")
DESCRIPTION_FILES = ("description.txt", "youtube-description.txt")


@dataclass
class Video:
    key: str                 # имя подпапки — по нему ролик узнаётся в состоянии
    folder: Path
    file: Path | None
    title: str
    description: str
    topic: str = ""
    tags: list[str] = field(default_factory=list)


def _read(folder: Path, names) -> str:
    for name in names:
        p = folder / name
        if p.exists():
            return p.read_text(encoding="utf-8-sig").strip()
    return ""


def _find_video(folder: Path) -> Path | None:
    found = sorted(folder.glob("*.mp4")) or sorted(folder.glob("*/*.mp4"))
    return found[0] if found else None


def scan(library: Path) -> list[Video]:
    if not library.exists():
        raise FileNotFoundError(f"Папка с роликами не найдена: {library}")
    videos = []
    for folder in sorted(p for p in library.iterdir() if p.is_dir()):
        tags_raw = _read(folder, ("tags.txt",)).replace("\n", ",")
        topic_lines = _read(folder, ("topic.txt",)).splitlines()
        videos.append(Video(
            key=folder.name,
            folder=folder,
            file=_find_video(folder),
            title=_read(folder, TITLE_FILES),
            description=_read(folder, DESCRIPTION_FILES),
            topic=topic_lines[0].strip() if topic_lines else "",
            tags=[t.strip() for t in tags_raw.split(",") if t.strip()],
        ))
    return videos
