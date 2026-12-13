"""Общий сценарий для страницы и командной строки: очередь, пробный прогон, загрузка,
обновление с YouTube, автопилот. Всё, что меняет state.json, пишет строку в журнал событий."""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import media, youtube
from .checks import Issue, check_all
from .config import Config
from .library import Video, scan
from .planner import QueueItem, build_queue
from .state import State, utcnow
from .stats import Stats, VideoStats

ANALYTICS_MAX_DAYS = 365


class DemoMode(RuntimeError):
    """Демо-настройки: к YouTube не обращаемся — ни загрузки, ни обновления."""

    def __init__(self):
        super().__init__("Это демо: загрузка и обновление с YouTube выключены. Для своего канала скопируйте "
                         "config.example.yaml в config.yaml и уберите строку demo.")


def _guard(cfg: Config) -> None:
    if cfg.demo:
        raise DemoMode()


@dataclass
class Snapshot:
    cfg: Config
    videos: list[Video]
    issues: dict[str, list[Issue]]
    state: State
    queue: list[QueueItem]
    now: datetime
    probes: dict[str, dict | None]

    @property
    def planned(self) -> list[QueueItem]:
        return [i for i in self.queue if i.status == "planned"]

    def count(self, status: str) -> int:
        return sum(i.status == status for i in self.queue)

    def item(self, key: str) -> QueueItem | None:
        return next((i for i in self.queue if i.video.key == key), None)


def snapshot(cfg: Config, now: datetime | None = None, use_probe: bool = True) -> Snapshot:
    now = now or datetime.now(timezone.utc)
    videos = scan(cfg.library)
    probes = media.probe_all([v.file for v in videos if v.file], cfg.cache_dir) if use_probe else {}
    issues = check_all(videos, probes)
    state = State(cfg.state_file)
    return Snapshot(cfg, videos, issues, state, build_queue(videos, issues, state, cfg, now), now, probes)


def dry_run(snap: Snapshot, n: int) -> list[tuple[QueueItem, dict]]:
    """Что ушло бы на YouTube при загрузке n роликов — без единого запроса к API."""
    return [(item, youtube.build_body(item.video, item.publish_at, snap.cfg)) for item in snap.planned[:n]]


def upload_items(snap: Snapshot, items: list[QueueItem], creds, by: str = "autopilot") -> list[dict]:
    """Загружает ролики в их слоты. После каждого — запись в state.json и строка журнала;
    на первой ошибке останавливается, уже загруженные не теряются."""
    results = []
    for item in items:
        body = youtube.build_body(item.video, item.publish_at, snap.cfg)
        try:
            video_id = youtube.upload(creds, item.video, body)
        except Exception as exc:
            snap.state.log("error", f"Не загружен «{item.video.title}»: {exc}")
            snap.state.save()
            results.append({"key": item.video.key, "title": item.video.title, "error": str(exc)})
            break
        snap.state.record(item.video.key, video_id, item.video.title, item.publish_at, source=by, save=False)
        snap.state.log("upload", f"Загружен «{item.video.title}» → выйдет {item.publish_at:%d.%m.%Y %H:%M}")
        snap.state.save()
        results.append({"key": item.video.key, "title": item.video.title,
                        "video_id": video_id, "publish_at": item.publish_at.isoformat()})
    return results


def upload_next(cfg: Config, n: int, interactive: bool = True) -> list[dict]:
    """Загружает n ближайших роликов очереди."""
    _guard(cfg)
    snap = snapshot(cfg)
    batch = snap.planned[:n]
    if not batch:
        return []
    creds = youtube.credentials(cfg.secrets_dir, interactive)
    return upload_items(snap, batch, creds)


def upload_one(cfg: Config, key: str, interactive: bool = False) -> dict:
    """Загружает один ролик очереди в его слот — например, со страницы ролика."""
    _guard(cfg)
    snap = snapshot(cfg)
    item = snap.item(key)
    if not item or item.status != "planned":
        raise ValueError(f"{key}: ролика нет в очереди на загрузку")
    creds = youtube.credentials(cfg.secrets_dir, interactive)
    return upload_items(snap, [item], creds)[0]


def due(snap: Snapshot, days: int) -> list[QueueItem]:
    """Ролики очереди, чьи слоты наступают в ближайшие days дней, — их пора загрузить."""
    edge = snap.now + timedelta(days=days)
    return [i for i in snap.planned if i.publish_at <= edge]


def autopilot(cfg: Config, days: int | None = None, yes: bool = False, interactive: bool = False) -> dict:
    """Проход автопилота для Планировщика задач.

    Без yes — только показывает, что загрузил бы. С yes — сначала обновляется с YouTube
    (ролик, выложенный вручную, не уйдёт второй раз), потом загружает ролики ближайших days дней.
    Не удалось обновиться — ничего не загружает.
    """
    days = cfg.days_ahead if days is None else days
    if not yes:
        snap = snapshot(cfg)
        return {"days": days, "due": due(snap, days), "uploaded": [], "dry": True}
    _guard(cfg)
    try:
        sync(cfg, interactive=interactive, open_browser=False)
    except Exception as exc:
        state = State(cfg.state_file)
        state.meta["last_autopilot"] = utcnow()
        state.log("error", f"Автопилот остановлен: не удалось обновиться с YouTube — {exc}")
        state.save()
        raise
    snap = snapshot(cfg)
    items = due(snap, days)
    results = upload_items(snap, items, youtube.credentials(cfg.secrets_dir, interactive)) if items else []
    ok = sum("video_id" in r for r in results)
    snap.state.meta["last_autopilot"] = utcnow()
    snap.state.log("autopilot", f"Автопилот: к загрузке на {days} дн. — {len(items)}, загружено {ok}")
    snap.state.save()
    return {"days": days, "due": items, "uploaded": results, "dry": False}


def norm_title(title: str) -> str:
    """Название для сравнения: без хештегов, кавычек, лишних пробелов и регистра.
    Хештеги часто дописывают к названию прямо на YouTube — на совпадение они не влияют."""
    title = re.sub(r"#\w+", " ", title)
    return re.sub(r'[\s"«»“”„]+', " ", title).strip().casefold()


def match_channel(videos: list[Video], channel: list[dict]) -> tuple[list[tuple[Video, dict]], list[dict]]:
    """Пары "ролик библиотеки — ролик канала" по названию и ролики канала без пары."""
    by_title: dict[str, dict] = {}
    for c in channel:  # в плейлисте загрузок новые идут первыми — при повторах берётся последняя загрузка
        by_title.setdefault(norm_title(c["title"]), c)
    pairs, used = [], set()
    for v in videos:
        c = by_title.get(norm_title(v.title)) if v.title else None
        if c and c["id"] not in used:
            pairs.append((v, c))
            used.add(c["id"])
    return pairs, [c for c in channel if c["id"] not in used]


def _parse(when: str | None) -> datetime | None:
    return datetime.fromisoformat(when.replace("Z", "+00:00")) if when else None


def analytics_period(channel: list[dict], today: date) -> date:
    """Начало периода аналитики: выход самого раннего ролика, но не раньше чем год назад."""
    dates = [_parse(c["when"]).date() for c in channel if c.get("when")]
    start = min(dates) if dates else today - timedelta(days=28)
    return max(start, today - timedelta(days=ANALYTICS_MAX_DAYS))


def _fetch_analytics(stats: Stats, creds, channel: list[dict], today: date) -> None:
    """Досмотр и просмотры по дням — если выдано право и API включена. Иначе — понятный статус."""
    if not youtube.has_analytics(creds):
        stats.analytics = {"status": "no_scope",
                           "note": "Нет права на аналитику: войдите заново — python -m autopilot login --no-browser"}
        return
    start = analytics_period(channel, today)
    try:
        days, per_video = youtube.analytics(creds, start, today)
    except youtube.AnalyticsUnavailable as exc:
        stats.analytics = {"status": exc.status, "note": str(exc)}
        return
    stats.daily = days
    for vid, a in per_video.items():
        s = stats.videos.get(vid)
        if s:
            s.avg_view_pct, s.avg_view_sec, s.minutes = a["avg_view_pct"], a["avg_view_sec"], a["minutes"]
    # Период — по дням, которые пришли: последние 2–3 дня YouTube Analytics отдаёт с задержкой.
    last = days[-1]["date"] if days else today.isoformat()
    note = f"{start.isoformat()} — {last}"
    if last < today.isoformat():
        note += " · последние дни YouTube отдаёт с задержкой"
    stats.analytics = {"status": "ok", "note": note}


def sync(cfg: Config, interactive: bool = True, open_browser: bool = True) -> dict:
    """Обновление с YouTube: ролики, которые уже есть на канале, отмечаются в state.json и больше
    не попадут в очередь; статистика канала и роликов пишется в stats.json. Сам канал не меняется."""
    _guard(cfg)
    snap = snapshot(cfg, use_probe=False)
    creds = youtube.credentials(cfg.secrets_dir, interactive, open_browser)
    info, channel = youtube.channel_videos(creds)
    pairs, rest = match_channel(snap.videos, channel)
    tz = ZoneInfo(cfg.timezone)
    updated = 0
    for v, c in pairs:
        old = snap.state.uploaded.get(v.key)
        if old and old.video_id == c["id"] and old.privacy == c["privacy"]:
            continue
        when = _parse(c["when"]) or snap.now
        snap.state.record(v.key, c["id"], c["title"], when.astimezone(tz),
                          source=old.source if old else "channel", privacy=c["privacy"], save=False)
        updated += 1

    stats = Stats(cfg.stats_file)
    old_stats = stats.videos
    stats.fetched_at, stats.demo, stats.channel = utcnow(), False, info
    stats.videos = {c["id"]: VideoStats(views=c["views"], likes=c["likes"], comments=c["comments"],
                                        duration=c["duration"]) for c in channel}
    for vid, s_ in stats.videos.items():  # досмотр из прошлого обновления не теряется
        prev = old_stats.get(vid)
        if prev:
            s_.avg_view_pct, s_.avg_view_sec, s_.minutes = prev.avg_view_pct, prev.avg_view_sec, prev.minutes
    today = datetime.now(tz).date()
    _fetch_analytics(stats, creds, channel, today)
    stats.remember_day(today.isoformat())
    stats.save()

    snap.state.meta["last_sync"] = utcnow()
    note = "" if stats.analytics["status"] == "ok" else " (без аналитики)"
    snap.state.log("sync", f"Обновлено с YouTube: на канале {len(channel)}, совпало {len(pairs)}{note}")
    snap.state.save()
    return {
        "channel": info.get("title", ""),
        "on_channel": len(channel),
        "matched": len(pairs),
        "updated": updated,
        "not_in_library": [c["title"] for c in rest],
        "not_on_channel": len(snap.videos) - len(pairs),
        "analytics": stats.analytics,
    }


def skip(cfg: Config, key: str, reason: str = "") -> None:
    """Не выкладывать ролик: он уходит из очереди, файлы остаются на месте."""
    state = State(cfg.state_file)
    if key not in {v.key for v in scan(cfg.library)}:
        raise KeyError(f"нет ролика {key} в библиотеке")
    if key in state.uploaded:
        raise ValueError(f"{key} уже на YouTube — убрать его можно только в YouTube Studio")
    state.skip(key, reason)
    state.log("skip", f"Не выкладывать: {key}" + (f" — {reason}" if reason else ""))
    state.save()


def unskip(cfg: Config, key: str) -> None:
    state = State(cfg.state_file)
    if key not in state.skipped:
        raise KeyError(f"{key} не отмечен как «не выкладывать»")
    state.unskip(key)
    state.log("skip", f"Вернули в очередь: {key}")
    state.save()
