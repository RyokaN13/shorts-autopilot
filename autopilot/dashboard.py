"""Данные для страниц: строки таблицы роликов, показатели канала, календарь, «требует внимания».

Страница к YouTube не ходит: всё собирается из библиотеки, state.json и stats.json.
"""
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import fmt, youtube
from .checks import Issue
from .core import Snapshot, due
from .planner import QueueItem
from .stats import Stats, VideoStats

STATUS_LABEL = {
    "published": "вышел",
    "scheduled": "запланирован",
    "private": "приватный",
    "queued": "в очереди",
    "blocked": "не пройдёт",
    "skipped": "не выкладывать",
}
TABS = [("all", "Все"), ("published", "Вышли"), ("scheduled", "Запланированы"), ("queued", "В очереди"),
        ("blocked", "Не пройдут"), ("skipped", "Не выкладывать"), ("private", "Приватные")]
SORTS = {"date": "Дата", "views": "Просмотры", "likes": "Лайки", "comments": "Комментарии",
         "er": "Вовлечённость", "retention": "Досмотр", "duration": "Длина", "title": "Название"}
PAGE_SIZE = 50
LOGIN_DAYS = 7          # вход приложения в режиме Testing живёт 7 дней
QUEUE_WARN_DAYS = 14    # очереди хватит меньше чем на две недели — пора добавлять ролики
SYNC_WARN_DAYS = 7


@dataclass
class Row:
    item: QueueItem
    status: str
    label: str
    stats: VideoStats | None
    duration: float | None   # секунды: со статистики YouTube, иначе по ffprobe
    skip_reason: str = ""

    @property
    def key(self) -> str:
        return self.item.video.key

    @property
    def title(self) -> str:
        return self.item.video.title or self.item.video.key

    @property
    def topic(self) -> str:
        return self.item.video.topic

    @property
    def when(self) -> datetime | None:
        return self.item.publish_at

    @property
    def video_id(self) -> str | None:
        return self.item.video_id

    @property
    def issues(self) -> list[Issue]:
        return self.item.issues

    @property
    def errors(self) -> int:
        return sum(i.level == "error" for i in self.issues)

    @property
    def warnings(self) -> int:
        return sum(i.level == "warning" for i in self.issues)

    def metric(self, name: str):
        s = self.stats
        if not s:
            return None
        return {"views": s.views, "likes": s.likes, "comments": s.comments, "er": s.engagement,
                "retention": s.avg_view_pct}.get(name)


def _status(item: QueueItem, now: datetime, last_sync: str | None) -> tuple[str, str]:
    if item.status == "planned":
        return "queued", STATUS_LABEL["queued"]
    if item.status in ("blocked", "skipped"):
        return item.status, STATUS_LABEL[item.status]
    rec = item.record
    if rec.privacy == "public":
        return "published", STATUS_LABEL["published"]
    if rec.privacy == "unlisted":
        return "private", "по ссылке"
    if item.publish_at > now:
        return "scheduled", STATUS_LABEL["scheduled"]
    # Время выхода прошло, а с YouTube с тех пор не обновлялись: YouTube выпускает ролик сам.
    synced = datetime.fromisoformat(last_sync) if last_sync else None
    if rec.source != "channel" and (synced is None or synced < item.publish_at):
        return "published", "вышел по расписанию"
    return "private", STATUS_LABEL["private"]


def rows(snap: Snapshot, stats: Stats) -> list[Row]:
    last_sync = snap.state.meta.get("last_sync")
    out = []
    for item in snap.queue:
        status, label = _status(item, snap.now, last_sync)
        st = stats.videos.get(item.video_id) if item.video_id else None
        probe = snap.probes.get(str(item.video.file)) if item.video.file else None
        dur = (st.duration if st and st.duration else None) or (probe or {}).get("duration")
        sk = snap.state.skipped.get(item.video.key)
        out.append(Row(item, status, label, st, dur, sk.reason if sk else ""))
    return out


def counts(all_rows: list[Row]) -> dict[str, int]:
    c = {k: 0 for k, _ in TABS}
    c["all"] = len(all_rows)
    for r in all_rows:
        c[r.status] += 1
    return c


def filter_rows(all_rows: list[Row], status: str = "all", q: str = "", sort: str = "date",
                desc: bool = True) -> list[Row]:
    found = [r for r in all_rows if status == "all" or r.status == status]
    q = q.strip().casefold()
    if q:
        found = [r for r in found if q in r.title.casefold() or q in r.key.casefold() or q in r.topic.casefold()]
    if sort == "title":
        return sorted(found, key=lambda r: r.title.casefold(), reverse=desc)
    if sort == "date":
        key = lambda r: r.when.timestamp() if r.when else None
    elif sort == "duration":
        key = lambda r: r.duration
    else:
        key = lambda r: r.metric(sort)
    have = [r for r in found if key(r) is not None]
    # Строки без значения (нет статистики, нет даты) — всегда в конце, при любом направлении.
    return sorted(have, key=key, reverse=desc) + [r for r in found if key(r) is None]


def paginate(items: list, page: int, size: int = PAGE_SIZE) -> tuple[list, int, int]:
    pages = max(1, -(-len(items) // size))
    page = min(max(1, page), pages)
    return items[(page - 1) * size: page * size], page, pages


# ---------- показатели канала ----------

@dataclass
class Kpi:
    label: str
    value: str
    note: str = ""
    hint: str = ""
    trend: list[float] = field(default_factory=list)


def _published(all_rows: list[Row]) -> list[Row]:
    return [r for r in all_rows if r.status == "published" and r.stats]


def kpis(all_rows: list[Row], stats: Stats, today: date) -> list[Kpi]:
    pub = _published(all_rows)
    ch = stats.channel
    views = [r.stats.views for r in pub]
    likes = sum(r.stats.likes for r in pub)
    comments = sum(r.stats.comments for r in pub)
    lib_views = sum(views)

    daily = stats.daily[-28:]
    hist = sorted(stats.channel_history.items())
    first = hist[0] if len(hist) > 1 else None

    def delta(name: str) -> str:
        if daily and name == "views":
            return f"{fmt.compact(sum(d['views'] for d in daily))} за 28 дн."
        if daily and name == "subscribers":
            n = sum(d.get("subs", 0) for d in daily)
            return f"{'+' if n >= 0 else '−'}{fmt.num(abs(n))} за 28 дн."
        if first:
            n = ch.get(name, 0) - first[1].get(name, 0)
            return f"{'+' if n >= 0 else '−'}{fmt.num(abs(n))} с {fmt.day(date.fromisoformat(first[0]))}"
        return "рост появится после следующих обновлений"

    with_ret = [r for r in pub if r.stats.avg_view_pct is not None and r.stats.views]
    if with_ret:
        w = sum(r.stats.views for r in with_ret)
        ret = sum(r.stats.avg_view_pct * r.stats.views for r in with_ret) / w
        ret_kpi = Kpi("Средний досмотр", fmt.pct(ret / 100, 0), "доля длины ролика, взвешено по просмотрам",
                      "У Shorts бывает больше 100 %: ролик досматривают и смотрят снова")
    else:
        ret_kpi = Kpi("Средний досмотр", "—", "нужна YouTube Analytics API",
                      "Включите API в Google Cloud и войдите заново — см. Настройки")

    return [
        Kpi("Подписчики", fmt.num(ch.get("subscribers")) if ch else "—", delta("subscribers") if ch else "",
            trend=[d.get("subs", 0) for d in daily]),
        Kpi("Просмотры канала", fmt.compact(ch.get("views")) if ch else "—", delta("views") if ch else "",
            f"Все просмотры канала: {fmt.num(ch.get('views'))}" if ch else "",
            trend=[d["views"] for d in daily]),
        Kpi("Медиана на ролик", fmt.num(statistics.median(views)) if views else "—",
            f"среднее {fmt.num(statistics.mean(views))} · {fmt.plural(len(views), 'ролик', 'ролика', 'роликов')}"
            if views else "нет вышедших роликов со статистикой",
            "Медиана не зависит от одного вирусного ролика — честнее среднего"),
        Kpi("Лайки и комментарии", fmt.num(likes + comments) if pub else "—",
            f"{fmt.plural(likes, 'лайк', 'лайка', 'лайков')} · {fmt.num(comments)} комм." if pub else ""),
        Kpi("Вовлечённость", fmt.pct((likes + comments) / lib_views) if lib_views else "—",
            "лайки и комментарии на 100 просмотров" if lib_views else ""),
        ret_kpi,
    ]


def top_videos(all_rows: list[Row], n: int = 5) -> list[Row]:
    return sorted(_published(all_rows), key=lambda r: r.stats.views, reverse=True)[:n]


@dataclass
class Topic:
    name: str
    count: int
    median: float
    total: int


def topics(all_rows: list[Row]) -> list[Topic]:
    groups: dict[str, list[int]] = {}
    for r in _published(all_rows):
        groups.setdefault(r.topic or "без темы", []).append(r.stats.views)
    out = [Topic(k, len(v), statistics.median(v), sum(v)) for k, v in groups.items()]
    return sorted(out, key=lambda t: t.median, reverse=True)


# ---------- календарь ----------

@dataclass
class Day:
    date: date
    entries: list[Row]
    free: list[str]
    today: bool
    past: bool

    @property
    def month_start(self) -> bool:
        return self.date.day == 1


def calendar(snap: Snapshot, all_rows: list[Row], weeks: int = 6) -> list[list[Day]]:
    tz = ZoneInfo(snap.cfg.timezone)
    now = snap.now.astimezone(tz)
    today = now.date()
    start = today - timedelta(days=today.weekday())
    by_day: dict[date, list[Row]] = {}
    for r in all_rows:
        if r.when and r.status in ("published", "scheduled", "queued", "private"):
            by_day.setdefault(r.when.astimezone(tz).date(), []).append(r)
    out = []
    for w in range(weeks):
        week = []
        for d in range(7):
            day = start + timedelta(days=w * 7 + d)
            entries = sorted(by_day.get(day, []), key=lambda r: r.when)
            free = []
            if day >= today:
                taken = len(entries)
                for slot in snap.cfg.slots:
                    if slot.weekday != day.weekday():
                        continue
                    hh, mm = (int(x) for x in slot.time.split(":"))
                    moment = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
                    if taken:
                        taken -= 1
                    elif moment > now:
                        free.append(slot.time)
            week.append(Day(day, entries, free, day == today, day < today))
        out.append(week)
    return out


def queue_until(all_rows: list[Row]) -> datetime | None:
    """Дата последнего ролика, который уже стоит в расписании (в очереди или запланирован)."""
    future = [r.when for r in all_rows if r.status in ("queued", "scheduled") and r.when]
    return max(future) if future else None


# ---------- требует внимания ----------

@dataclass
class Alert:
    level: str   # critical | warning | info
    text: str
    link: str = ""
    action: str = ""


def alerts(snap: Snapshot, all_rows: list[Row], stats: Stats, login: dict | None) -> list[Alert]:
    cfg, now = snap.cfg, snap.now
    out: list[Alert] = []
    c = counts(all_rows)

    if c["blocked"]:
        out.append(Alert("critical", "Не пройдут проверку и не попадут в очередь: "
                                     f"{fmt.plural(c['blocked'], 'ролик', 'ролика', 'роликов')}",
                         "/videos?status=blocked", "Посмотреть"))

    pending = due(snap, cfg.days_ahead)
    if pending:
        out.append(Alert("warning", f"Пора загрузить: {fmt.plural(len(pending), 'ролик', 'ролика', 'роликов')} "
                                    f"со слотами в ближайшие {cfg.days_ahead} дн. — первый {fmt.when(pending[0].publish_at)}",
                         "/schedule", "К расписанию"))

    until = queue_until(all_rows)
    if until is None:
        out.append(Alert("critical", "Очередь пуста: в расписании нет ни одного ролика", "/schedule"))
    elif (until - now).days < QUEUE_WARN_DAYS:
        out.append(Alert("warning", f"Очереди хватит до {fmt.day_full(until)} — добавьте ролики в папку библиотеки",
                         "/schedule"))

    warned = [r for r in all_rows if r.status == "queued" and r.warnings]
    if warned:
        out.append(Alert("info", f"Замечания проверки у {fmt.plural(len(warned), 'ролика', 'роликов', 'роликов')} "
                                 "в очереди — загрузке не мешают", "/videos?status=queued"))

    if not cfg.demo and login is not None:
        if not login["client"]:
            out.append(Alert("warning", "Нет ключа Google (secrets/client_secret.json) — загрузка и обновление "
                                        "недоступны", "/settings"))
        elif not login["token"]:
            out.append(Alert("warning", "Вход в Google не выполнен: python -m autopilot login --no-browser",
                             "/settings"))
        elif login["login_at"]:
            age = now - datetime.fromisoformat(login["login_at"])
            if age > timedelta(days=LOGIN_DAYS):
                out.append(Alert("warning", "Вход в Google старше 7 дней: у приложения в режиме Testing он мог "
                                            "истечь — войдите заново, если обновление не пройдёт", "/settings"))

        last = snap.state.meta.get("last_sync")
        if not last:
            out.append(Alert("warning", "Ещё не обновлялись с YouTube — нажмите «Обновить с YouTube»"))
        elif now - datetime.fromisoformat(last) > timedelta(days=SYNC_WARN_DAYS):
            out.append(Alert("info", f"Последнее обновление с YouTube — {fmt.ago(last, now)}"))

        status = stats.analytics.get("status")
        if stats.has_data and status != "ok":
            note = {"no_scope": "нет права на аналитику — войдите заново",
                    "disabled": "YouTube Analytics API не включена в Google Cloud",
                    "unknown": "аналитику ещё не запрашивали — обновите с YouTube после входа"}.get(
                status, stats.analytics.get("note", ""))
            out.append(Alert("info", f"Досмотр и просмотры по дням недоступны: {note}", "/settings"))

    private = [r for r in all_rows if r.status == "private"]
    if private:
        out.append(Alert("info", "Загружены, но не публичные: "
                                 f"{fmt.plural(len(private), 'ролик', 'ролика', 'роликов')} — проверьте в YouTube Studio",
                         "/videos?status=private"))
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(out, key=lambda a: order[a.level])


def login_state(cfg) -> dict:
    info = youtube.login_info(cfg.secrets_dir)
    info["has"] = {name: scope in info["scopes"] for name, scope in
                   (("upload", youtube.UPLOAD), ("readonly", youtube.READONLY), ("analytics", youtube.ANALYTICS))}
    if info["login_at"]:
        info["expires"] = datetime.fromisoformat(info["login_at"]) + timedelta(days=LOGIN_DAYS)
    return info


def today_in(cfg, now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(cfg.timezone)).date()
