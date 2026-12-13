"""Демо-канал: 120 роликов-заглушек, состояние и образец статистики.

Нужен, чтобы посмотреть сервис без своих видео и без Google. Что получится:
  demo/library/   120 папок с роликами (4 секунды цветного фона), названиями, описаниями и темами;
                  один ролик нарочно с ошибками, один горизонтальный — так видно, как работает проверка;
  demo/state.json 100 роликов «уже на канале» (выходили пн/ср/пт в 18:00), 3 запланированы, 1 исключён;
  demo/stats.json выдуманная статистика: просмотры, лайки, досмотр, рост по дням, просмотры канала по дням.
Всё помечено как демо (demo: true), страница показывает баннер «демо-данные». Нужен ffmpeg в PATH.

Запуск: python demo/make_demo.py   (повторный запуск пересобирает данные на сегодняшнюю дату)
"""
import json
import math
import random
import shutil
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
LIB = ROOT / "library"
TZ = ZoneInfo("Europe/Moscow")
TAGS = "#кулинария #рецепты #shorts"
TOTAL, PUBLISHED, SCHEDULED = 120, 100, 3

TOPICS = {  # тема: цвет фона и блюда
    "напитки": ("0x1d2433", ["Кофе в турке", "Чай без горечи", "Какао на воде", "Лимонад из имбиря", "Морс за 5 минут",
                             "Холодный кофе", "Глинтвейн без вина", "Матча дома", "Компот из сухофруктов", "Смузи из шпината"]),
    "выпечка": ("0x33251d", ["Блины без комочков", "Хлеб без замеса", "Шарлотка за 10 минут", "Сырники как в кафе",
                             "Оладьи на кефире", "Пицца на сковороде", "Печенье из трёх продуктов", "Лаваш дома",
                             "Маффины в кружке", "Круассаны из готового теста"]),
    "закуски": ("0x23301f", ["Салат за две минуты", "Брускетты с томатами", "Хумус без блендера", "Гренки из батона",
                             "Соус к чему угодно", "Яйца пашот без стресса", "Сэндвич в дорогу", "Овощи на гриле",
                             "Паштет из печени", "Чипсы из лаваша"]),
    "горячее": ("0x2e1d33", ["Паста за 15 минут", "Плов в кастрюле", "Курица в духовке", "Гречка по-купечески",
                             "Суп из того, что есть", "Котлеты без хлеба", "Рис, который не слипается", "Жаркое в горшочке",
                             "Рыба на пару", "Шакшука на завтрак"]),
    "лайфхаки": ("0x1d3033", ["Как резать лук без слёз", "Как хранить зелень", "Как почистить чеснок за 10 секунд",
                              "Как спасти пересоленный суп", "Как выбрать авокадо", "Как заточить нож о кружку",
                              "Как не сжечь сковороду", "Как разморозить мясо быстро", "Как сварить яйцо всмятку",
                              "Как убрать запах с рук"]),
}
SLUGS = {"напитки": "drinks", "выпечка": "baking", "закуски": "snacks", "горячее": "mains", "лайфхаки": "tips"}
VARIANTS = ["", " — проверено", ": разбор ошибок", " за минуту", " — бабушкин способ", " без лишней посуды",
            ", который получится у всех", ": три способа", " — честный тест", " на каждый день", " — версия 2.0",
            " по-новому"]


def make_clip(path: Path, color: str, size: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c={color}:s={size}:d=4:r=30",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
        check=True,
    )


def catalog() -> list[dict]:
    """120 роликов: темы идут вперемешку, у каждого своё название."""
    rnd = random.Random(7)
    names = {t: list(dishes) for t, (_, dishes) in TOPICS.items()}
    order = list(TOPICS)
    out, used = [], set()
    for i in range(TOTAL):
        topic = order[i % len(order)] if i % 7 else rnd.choice(order)
        while True:
            title = rnd.choice(names[topic]) + rnd.choice(VARIANTS)
            if title not in used:
                used.add(title)
                break
        out.append({"n": i + 1, "title": title, "topic": topic})
    # два ролика с ошибками и один горизонтальный — среди тех, что ещё не вышли
    out[110].update(title="Лучший <рецепт> года", bad="hashtags")
    out[114].update(title="Омлет в кружке — снято горизонтально", wide=True)
    return out


def publish_dates(n: int, today: date) -> list[datetime]:
    """n прошедших слотов пн/ср/пт 18:00 до сегодняшнего дня (не включая)."""
    out, d = [], today - timedelta(days=1)
    while len(out) < n:
        if d.weekday() in (0, 2, 4):
            out.append(datetime.combine(d, time(18, 0), TZ))
        d -= timedelta(days=1)
    return out[::-1]


def future_slots(n: int, now: datetime) -> list[datetime]:
    out, d = [], now.date()
    while len(out) < n:
        if d.weekday() in (0, 2, 4):
            moment = datetime.combine(d, time(18, 0), TZ)
            if moment > now + timedelta(hours=1):
                out.append(moment)
        d += timedelta(days=1)
    return out


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def build_data(videos: list[dict], now: datetime) -> tuple[dict, dict]:
    rnd = random.Random(42)
    today = now.date()
    dates = publish_dates(PUBLISHED, today)
    slots = future_slots(SCHEDULED, now)
    uploaded, svideos = {}, {}
    history_days = [today - timedelta(days=k) for k in range(29, -1, -1)]
    history = {d.isoformat(): {} for d in history_days}

    for i, v in enumerate(videos[:PUBLISHED]):
        vid = f"demo{v['n']:07d}"
        when = dates[i]
        age = (today - when.date()).days + 1
        # канал растёт: новые ролики в среднем смотрят больше; редкий ролик «выстреливает»
        base = math.exp(rnd.gauss(6.4 + 1.1 * i / PUBLISHED, 0.55))
        if rnd.random() < 0.05:
            base *= rnd.uniform(5, 12)
        views = int(base * min(1.0, 0.35 + 0.65 * min(age, 14) / 14))
        likes = int(views * rnd.uniform(0.025, 0.06))
        dur = rnd.randint(18, 58)
        pct = rnd.uniform(58, 112)
        uploaded[v["key"]] = {"video_id": vid, "title": v["title"], "publish_at": when.isoformat(),
                              "uploaded_at": iso(now), "source": "autopilot" if i >= 60 else "channel",
                              "privacy": "public"}
        svideos[vid] = {"views": views, "likes": likes, "comments": int(likes * rnd.uniform(0.05, 0.2)),
                        "duration": dur, "avg_view_pct": round(pct, 1), "avg_view_sec": round(dur * pct / 100, 1),
                        "minutes": round(views * dur * pct / 100 / 60, 1)}
        for d in history_days:  # рост: почти все просмотры — в первые две недели
            if d >= when.date():
                k = min((d - when.date()).days + 1, 14) / min(age, 14)
                history[d.isoformat()][vid] = int(views * (1 - (1 - k) ** 2))

    for v, slot in zip(videos[PUBLISHED:PUBLISHED + SCHEDULED], slots):
        uploaded[v["key"]] = {"video_id": f"demo{v['n']:07d}", "title": v["title"],
                              "publish_at": slot.isoformat(), "uploaded_at": iso(now), "source": "autopilot",
                              "privacy": "private"}

    total = sum(s["views"] for s in svideos.values())
    daily, subs = [], 1180
    for k in range(119, -1, -1):
        d = today - timedelta(days=k)
        views = int(total / 140 * (0.6 + 0.8 * (119 - k) / 119) * rnd.uniform(0.7, 1.3))
        gained = max(0, int(rnd.gauss(views / 320, 2)))
        daily.append({"date": d.isoformat(), "views": views, "minutes": round(views * 0.4, 1), "subs": gained})
        subs += gained
    channel = {"id": "demo", "title": "Демо-канал", "subscribers": subs, "views": total + 18_000,
               "videos": PUBLISHED + SCHEDULED}
    channel_history = {}
    for d in history_days:
        k = (today - d).days
        channel_history[d.isoformat()] = {"subscribers": subs - sum(x["subs"] for x in daily[len(daily) - k:]),
                                          "views": channel["views"] - sum(x["views"] for x in daily[len(daily) - k:]),
                                          "videos": channel["videos"]}

    events = [{"at": iso(now - timedelta(minutes=5)), "kind": "sync",
               "text": f"Обновлено с YouTube: на канале {PUBLISHED + SCHEDULED}, совпало {PUBLISHED + SCHEDULED}"}]
    for v, slot in reversed(list(zip(videos[PUBLISHED:PUBLISHED + SCHEDULED], slots))):
        events.append({"at": iso(now - timedelta(hours=20)), "kind": "upload",
                       "text": f"Загружен «{v['title']}» → выйдет {slot:%d.%m.%Y %H:%M}"})
    events.append({"at": iso(now - timedelta(hours=20, minutes=1)), "kind": "autopilot",
                   "text": f"Автопилот: к загрузке на 7 дн. — {SCHEDULED}, загружено {SCHEDULED}"})
    skipped_key = videos[PUBLISHED + 6]["key"]
    events.append({"at": iso(now - timedelta(days=2)), "kind": "skip",
                   "text": f"Не выкладывать: {skipped_key} — переснять звук"})

    state = {"uploaded": uploaded,
             "skipped": {skipped_key: {"reason": "переснять звук", "at": iso(now - timedelta(days=2))}},
             "meta": {"last_sync": iso(now - timedelta(minutes=5)),
                      "last_autopilot": iso(now - timedelta(hours=20, minutes=1))},
             "events": events}
    stats = {"fetched_at": iso(now - timedelta(minutes=5)), "demo": True, "channel": channel, "videos": svideos,
             "history": history, "channel_history": channel_history, "daily": daily,
             "analytics": {"status": "ok", "note": f"{daily[0]['date']} — {today.isoformat()} (демо)"}}
    return state, stats


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if not shutil.which("ffmpeg"):
        raise SystemExit("Нужен ffmpeg в PATH: https://ffmpeg.org/download.html")
    videos = catalog()
    if LIB.exists():
        shutil.rmtree(LIB)
    clips = ROOT / ".clips"
    clips.mkdir(exist_ok=True)
    for topic, (color, _) in TOPICS.items():  # один клип на тему — остальные копии, так быстрее
        make_clip(clips / f"{topic}.mp4", color, "1080x1920")
    make_clip(clips / "wide.mp4", "0x2b2b2b", "1920x1080")

    for v in videos:
        folder = LIB / f"{v['n']:03d}-{SLUGS[v['topic']]}"
        v["folder"] = folder
        folder.mkdir(parents=True)
        shutil.copy2(clips / ("wide.mp4" if v.get("wide") else f"{v['topic']}.mp4"), folder / "video.mp4")
        (folder / "title.txt").write_text(v["title"], encoding="utf-8")
        text = "Короткий рецепт без воды: что взять, сколько ждать и где обычно ошибаются."
        if v.get("bad"):
            text = "Слишком много хештегов. " + " ".join(f"#тег{i}" for i in range(20))
        (folder / "description.txt").write_text(text if v.get("bad") else f"{text}\n\n{TAGS}", encoding="utf-8")
        (folder / "topic.txt").write_text(v["topic"], encoding="utf-8")
    shutil.rmtree(clips)

    for v in videos:  # ключ ролика = имя папки
        v["key"] = v["folder"].name
    state, stats = build_data(videos, datetime.now(timezone.utc))
    for name, data in (("state.json", state), ("stats.json", stats)):
        (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Готово: {len(videos)} роликов в {LIB.relative_to(ROOT.parent)}, "
          f"demo/state.json и demo/stats.json (демо-данные). Запуск страницы: python app.py")


if __name__ == "__main__":
    main()
