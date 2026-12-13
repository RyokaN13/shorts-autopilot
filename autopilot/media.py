"""Видеофайлы: кэш ffprobe и превью кадра через ffmpeg.

Кэш лежит в cache_dir (по умолчанию .cache/) и в git не попадает:
  probe.json        — длительность и размер кадра; ключ — путь, размер и время изменения файла;
  thumbs/<key>.jpg  — кадр ролика для таблицы и карточки.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .checks import probe

_lock = threading.Lock()


def _stamp(path: Path) -> str:
    st = path.stat()
    return f"{st.st_size}:{st.st_mtime_ns}"


def probe_all(files: list[Path], cache_dir: Path) -> dict[str, dict | None]:
    """ffprobe для каждого файла; уже проверенные и не изменившиеся берутся из кэша.
    Новые проверяются параллельно — первая загрузка страницы на сотню роликов не ждёт минуту."""
    cache_file = cache_dir / "probe.json"
    with _lock:
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}
    result, todo = {}, []
    for f in files:
        hit = cache.get(str(f))
        if hit and hit.get("stamp") == _stamp(f):
            result[str(f)] = hit["info"]
        else:
            todo.append(f)
    if todo:
        with ThreadPoolExecutor(max_workers=min(8, len(todo))) as pool:
            for f, info in zip(todo, pool.map(probe, todo)):
                result[str(f)] = info
                if info is not None:  # нет ffprobe — не запоминаем, проверим, когда появится
                    cache[str(f)] = {"stamp": _stamp(f), "info": info}
        with _lock:
            cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, cache_file)
    return result


def thumbnail(video_file: Path, key: str, cache_dir: Path, width: int = 360) -> Path | None:
    """Кадр на первой секунде, JPEG шириной width. None — нет ffmpeg или файл не читается."""
    out = cache_dir / "thumbs" / f"{key}.jpg"
    if out.exists() and out.stat().st_mtime >= video_file.stat().st_mtime:
        return out
    if not shutil.which("ffmpeg"):
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    # Уникальный временный файл: два запроса одного превью не пишут в один файл.
    fd, tmp = tempfile.mkstemp(suffix=".jpg", dir=out.parent)
    os.close(fd)
    try:
        for seek in ("1", "0"):  # ролик короче секунды — берём первый кадр
            r = subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-ss", seek, "-i", str(video_file),
                 "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", tmp],
                capture_output=True, timeout=60,
            )
            if r.returncode == 0 and os.path.getsize(tmp) > 0:
                os.replace(tmp, out)
                return out
        return None
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
