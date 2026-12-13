"""Командная строка: python -m autopilot <команда>.

  check                   проверить ролики
  plan                    показать очередь
  stats                   показатели канала и топ роликов (из последнего обновления)
  upload --dry-run -n 3   что ушло бы на YouTube, без загрузки
  upload -n 1 --yes       загрузить ближайшие ролики очереди
  run [--days N] [--yes]  автопилот: обновиться с YouTube и загрузить ролики ближайших N дней
                          (без --yes — только показать); для Планировщика задач
  sync [--no-browser]     обновить с YouTube: что уже выложено, статистика, аналитика
  skip KEY [-r причина]   не выкладывать ролик (unskip KEY — вернуть)
  login [--no-browser]    войти в Google (браузер или ссылка)
"""
import argparse
import json
import sys

from . import config as config_mod
from . import core, dashboard, youtube
from .fmt import num, when
from .stats import Stats

MARK = {"published": "вышел", "scheduled": "запланирован", "private": "приватный", "queued": "в очереди",
        "blocked": "НЕ ПРОЙДЁТ", "skipped": "не выкладывать"}


def _print_uploads(results: list[dict]) -> int:
    for r in results:
        if "error" in r:
            print(f"ОШИБКА  {r['title']}: {r['error']}")
            return 1
        print(f"загружен  {r['title']} → https://studio.youtube.com/video/{r['video_id']}/edit"
              f"  выход {r['publish_at']}")
    return 0


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m autopilot", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="путь к config.yaml (по умолчанию config.yaml или демо-настройки)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("plan")
    sub.add_parser("stats")
    up = sub.add_parser("upload")
    up.add_argument("-n", type=int, default=1, help="сколько роликов загрузить")
    up.add_argument("--dry-run", action="store_true", help="только показать, ничего не загружать")
    up.add_argument("--yes", action="store_true", help="подтверждение настоящей загрузки")
    rn = sub.add_parser("run")
    rn.add_argument("--days", type=int, help="на сколько дней вперёд (по умолчанию autopilot.days_ahead)")
    rn.add_argument("--yes", action="store_true", help="подтверждение настоящей загрузки")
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
    print(f"Настройки: {cfg.path.name} · библиотека: {cfg.library}" + (" · ДЕМО" if cfg.demo else ""))
    try:
        return run(a, cfg)
    except (core.DemoMode, youtube.LoginNeeded, KeyError, ValueError) as exc:
        print("ОШИБКА ", exc.args[0] if exc.args else exc)
        return 2


def run(a, cfg) -> int:
    if a.cmd == "login":
        if cfg.demo:
            raise core.DemoMode()
        youtube.credentials(cfg.secrets_dir, interactive=True, open_browser=not a.no_browser, force=True)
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
        print("Аналитика:", "есть" if r["analytics"]["status"] == "ok" else r["analytics"]["note"])
        for t in r["not_in_library"]:
            print("  на канале, но не в библиотеке:", t)
        return 0

    if a.cmd == "run":
        r = core.autopilot(cfg, days=a.days, yes=a.yes)
        if r["dry"]:
            print(f"Автопилот (просмотр): слоты в ближайшие {r['days']} дн. — {len(r['due'])}")
            for i in r["due"]:
                print(f"  {when(i.publish_at):18} {i.video.title}")
            if r["due"]:
                print("Загрузить: python -m autopilot run --yes")
            return 0
        print(f"Автопилот: к загрузке {len(r['due'])}, загружено {sum('video_id' in x for x in r['uploaded'])}")
        return _print_uploads(r["uploaded"])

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
        stats = Stats(cfg.stats_file)
        for r in dashboard.rows(snap, stats):
            topic = f" [{r.topic}]" if r.topic else ""
            print(f"{when(r.when):18} {MARK[r.status]:14} {r.title}{topic}")
        return 0

    if a.cmd == "stats":
        stats = Stats(cfg.stats_file)
        if not stats.has_data:
            print("Статистики нет: python -m autopilot sync")
            return 1
        rows = dashboard.rows(snap, stats)
        for k in dashboard.kpis(rows, stats, dashboard.today_in(cfg)):
            print(f"{k.label:22} {k.value:>12}   {k.note}")
        print("\nСамые просматриваемые:")
        for r in dashboard.top_videos(rows, 10):
            print(f"  {num(r.stats.views):>8}  {r.title}")
        print(f"\nОбновлено: {stats.fetched_at} · аналитика: {stats.analytics.get('status')}")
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
        return _print_uploads(core.upload_next(cfg, a.n))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
