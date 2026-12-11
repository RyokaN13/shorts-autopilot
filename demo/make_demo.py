"""Демо-библиотека: 7 коротких роликов-заглушек с названиями и описаниями.

Нужна, чтобы попробовать сервис без своих видео. Два ролика нарочно с ошибками —
так видно, как работает проверка. Требуется ffmpeg в PATH.

Запуск: python demo/make_demo.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent / "library"
TAGS = "#кулинария #рецепты #shorts"

VIDEOS = [
    ("01-coffee", "Кофе за 60 секунд", "напитки", "Турка, вода и одна хитрость с солью."),
    ("02-tea", "Чай, который не горчит", "напитки", "Всё дело в температуре воды."),
    ("03-pancakes", "Блины без комочков", "выпечка", "Мука в молоко, а не наоборот."),
    ("04-salad", "Салат за две минуты", "закуски", "Три продукта из холодильника."),
    ("05-bread", "Хлеб без замеса", "выпечка", "Тесто само подходит за ночь."),
    ("06-broken", "Лучший <рецепт> года", "закуски",
     "Слишком много хештегов. " + " ".join(f"#тег{i}" for i in range(20))),
    ("07-wide", "Омлет в кружке", "завтраки", "Снято горизонтально — Shorts так не выйдет."),
]
COLORS = ["0x1d2433", "0x23301f", "0x33251d", "0x1d3033", "0x2e1d33", "0x331d22", "0x2b2b2b"]


def make_clip(path: Path, color: str, size: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c={color}:s={size}:d=4:r=30",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if not shutil.which("ffmpeg"):
        raise SystemExit("Нужен ffmpeg в PATH: https://ffmpeg.org/download.html")
    for (key, title, topic, text), color in zip(VIDEOS, COLORS):
        folder = LIB / key
        folder.mkdir(parents=True, exist_ok=True)
        size = "1920x1080" if key == "07-wide" else "1080x1920"
        make_clip(folder / "video.mp4", color, size)
        (folder / "title.txt").write_text(title, encoding="utf-8")
        description = text if "#" in text else f"{text}\n\n{TAGS}"
        (folder / "description.txt").write_text(description, encoding="utf-8")
        (folder / "topic.txt").write_text(topic, encoding="utf-8")
        print("готово", folder.relative_to(LIB.parent.parent))


if __name__ == "__main__":
    main()
