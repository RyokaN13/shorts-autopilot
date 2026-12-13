"""Проверка ролика до загрузки — по правилам YouTube Data API и YouTube Shorts.

error   — ролик в очередь не попадёт;
warning — попадёт, но стоит посмотреть.
"""
import json
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass

from .library import Video

TITLE_MAX = 100            # символов, videos.insert: snippet.title
DESCRIPTION_MAX = 5000     # байт UTF-8, videos.insert: snippet.description
HASHTAGS_MAX = 15          # больше — YouTube игнорирует все хештеги ролика
SHORTS_MAX_SECONDS = 180   # Shorts — до 3 минут, вертикальные или квадратные


@dataclass
class Issue:
    level: str  # "error" | "warning"
    text: str


def probe(path) -> dict | None:
    """Длительность и размер кадра через ffprobe; None, если ffprobe нет."""
    if not shutil.which("ffprobe"):
        return None
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if out.returncode != 0:
        return {"broken": True}
    data = json.loads(out.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "duration": float(data.get("format", {}).get("duration", 0) or 0),
    }


def check(video: Video, title_counts: Counter, info: dict | None = None) -> list[Issue]:
    """info — результат probe() для файла ролика; None — видео не проверяем (нет ffprobe или не нужно)."""
    issues = []
    err = lambda t: issues.append(Issue("error", t))
    warn = lambda t: issues.append(Issue("warning", t))

    if video.file is None:
        err("нет файла .mp4")
    elif video.file.stat().st_size == 0:
        err("файл .mp4 пустой")

    if not video.title:
        err("нет названия (title.txt)")
    else:
        if len(video.title) > TITLE_MAX:
            err(f"название длиннее {TITLE_MAX} символов ({len(video.title)})")
        if title_counts[video.title.casefold()] > 1:
            warn("такое же название есть у другого ролика")

    if not video.description:
        warn("нет описания (description.txt)")
    elif len(video.description.encode("utf-8")) > DESCRIPTION_MAX:
        err(f"описание больше {DESCRIPTION_MAX} байт")

    for name, text in (("название", video.title), ("описание", video.description)):
        if "<" in text or ">" in text:
            err(f"{name}: YouTube не принимает символы < и >")

    hashtags = re.findall(r"#\w+", video.description)
    if len(hashtags) > HASHTAGS_MAX:
        err(f"{len(hashtags)} хештегов — больше {HASHTAGS_MAX}, YouTube проигнорирует все")

    if info and video.file is not None:
        if info.get("broken"):
            err("ffprobe не может прочитать видео")
        else:
            if info["duration"] > SHORTS_MAX_SECONDS:
                warn(f"длиннее 3 минут ({info['duration']:.0f} с) — выйдет обычным видео, не Shorts")
            if info["width"] and info["height"] and info["width"] > info["height"]:
                warn("горизонтальное видео — выйдет обычным видео, не Shorts")

    return issues


def check_all(videos: list[Video], probes: dict | None = None) -> dict[str, list[Issue]]:
    """probes: путь файла → результат probe() (см. media.probe_all); без него видео не проверяется."""
    probes = probes or {}
    counts = Counter(v.title.casefold() for v in videos if v.title)
    return {v.key: check(v, counts, probes.get(str(v.file)) if v.file else None) for v in videos}
