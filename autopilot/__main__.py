"""Командная строка: python -m autopilot <команда>.

  check                 проверить ролики
  plan                  показать очередь
  upload --dry-run -n 3 что ушло бы на YouTube, без загрузки
  upload -n 1 --yes     загрузить ближайшие ролики очереди
  sync [--no-browser]   сверить с каналом: что уже выложено, статистика
  skip KEY [-r причина] не выкладывать ролик (unskip KEY — вернуть)
  login [--no-browser]  войти в Google (браузер или ссылка)
"""
import argparse
import json
import sys

from . import config as config_mod
from . import core, youtube

MONTHS = "янв фев мар апр мая июн июл авг сен окт ноя дек".split()
DAYS = "пн вт ср чт пт сб вс".split()


def when(dt) -> str:
    return f"{DAYS[dt.weekday()]} {dt.day} {MONTHS[dt.month - 1]} {dt:%H:%M}" if dt else "—"


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m autopilot", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="путь к config.yaml (по умолчанию config.yaml или демо-настройки)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("plan")
    up = sub.add_parser("upload")
    up.add_argument("-n", type=int, default=1, help="сколько роликов загрузить")
    up.add_argument("--dry-run", action="store_true", help="только показать, ничего не загружать")
    up.add_argument("--yes", action="store_true", help="подтверждение настоящей загрузки")
    sy = sub.add_parser("sync")
    sy.add_argument("--no-browser", action="store_true", help="при входе напечатать ссылку")
    sk = sub.add_parser("skip")
    sk.add_argument("key", help="имя папки ролика")
    sk.add_argument("-r", "--reason", default="", help="почему не выкладывать")
    us = sub.add_parser("unskip")
    us.add_argument("key", help="имя папки ролика")
    lg = sub.add_parser("login")
    lg.add_argument("--no-browser", action="store_true", help="не открывать браузер, напечатать ссылку")
    a = ap.parse_args(argv)

    cfg = config_mod.load(a.config)
    print(f"Настройки: {cfg.path.name} · библиотека: {cfg.library}")

    if a.cmd == "login":
        youtube.credentials(cfg.secrets_dir, interactive=True, open_browser=not a.no_browser)
        print("Вход выполнен, токен сохранён в", cfg.secrets_dir)
        return 0

    if a.cmd == "skip":
        core.skip(cfg, a.key, a.reason)
        print(f"{a.key}: не выкладывать — убран из очереди")
        return 0
    if a.cmd == "unskip":
        core.unskip(cfg, a.key)
        print(f"{a.key}: возвращён в очередь")
        return 0

    if a.cmd == "sync":
        r = core.sync(cfg, interactive=True, open_browser=not a.no_browser)
        print(f"Канал «{r['channel']}»: роликов {r['on_channel']}, совпало с библиотекой {r['matched']}, "
              f"обновлено записей {r['updated']}; в библиотеке нет на канале: {r['not_on_channel']}")
        for t in r["not_in_library"]:
            print("  на канале, но не в библиотеке:", t)
        return 0

    snap = core.snapshot(cfg)

    if a.cmd == "check":
        bad = 0
        for v in snap.videos:
            for i in snap.issues[v.key]:
                bad += i.level == "error"
                print(f"{'ОШИБКА' if i.level == 'error' else 'внимание'}  {v.key}: {i.text}")
        print(f"Роликов: {len(snap.videos)}, с ошибками: {snap.count('blocked')}")
        return 1 if bad else 0

    if a.cmd == "plan":
        for item in snap.queue:
            mark = {"uploaded": "на YouTube", "planned": "в очереди", "blocked": "НЕ ПРОЙДЁТ",
                    "skipped": "не выкладывать"}[item.status]
            topic = f" [{item.video.topic}]" if item.video.topic else ""
            print(f"{when(item.publish_at):18} {mark:10} {item.video.title or item.video.key}{topic}")
        return 0

    if a.cmd == "upload":
        if a.dry_run:
            for item, body in core.dry_run(snap, a.n):
                print(f"\n{item.video.key} → {when(item.publish_at)}  файл: {item.video.file.name}")
                print(json.dumps(body, ensure_ascii=False, indent=2))
            return 0
        if not a.yes:
            print("Это настоящая загрузка на YouTube. Добавьте --yes или начните с --dry-run.")
            return 2
        for r in core.upload_next(cfg, a.n):
            if "error" in r:
                print(f"ОШИБКА  {r['title']}: {r['error']}")
                return 1
            print(f"загружен  {r['title']} → https://studio.youtube.com/video/{r['video_id']}/edit"
                  f"  выход {r['publish_at']}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
