"""Локальная страница Shorts Autopilot: обзор канала, ролики, расписание, настройки.

Запуск: python app.py → http://127.0.0.1:5000
Страница сама к YouTube не ходит: только по кнопкам «Обновить с YouTube» и «Загрузить».
"""
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from markupsafe import Markup

from autopilot import charts, core, dashboard, fmt, media, youtube
from autopilot import config as config_mod
from autopilot.library import scan
from autopilot.stats import Stats
from autopilot.youtube import AnalyticsUnavailable, LoginNeeded

app = Flask(__name__)
app.secret_key = "local-only"  # только для flash-сообщений; страница слушает 127.0.0.1
for name in ("when", "day", "day_full", "num", "compact", "pct", "duration", "ago"):
    app.jinja_env.filters[name] = getattr(fmt, name)
app.jinja_env.filters["pretty"] = lambda body: json.dumps(body, ensure_ascii=False, indent=2)
app.jinja_env.filters["dt"] = lambda iso: datetime.fromisoformat(iso) if iso else None
app.jinja_env.filters["local"] = lambda iso, tz: datetime.fromisoformat(iso).astimezone(ZoneInfo(tz)) if iso else None
app.jinja_env.globals.update(MONTHS=fmt.MONTHS, DAYS=fmt.DAYS)

KNOWN_ERRORS = (core.DemoMode, LoginNeeded, AnalyticsUnavailable, ValueError, KeyError)


@app.template_filter("short")
def short_path(path: Path) -> str:
    """Путь от корня проекта, если папка внутри него, — без лишних подробностей о машине."""
    try:
        return path.relative_to(config_mod.ROOT).as_posix()
    except ValueError:
        return path.name


def context(use_probe: bool = True) -> dict:
    cfg = config_mod.load()
    snap = core.snapshot(cfg, use_probe=use_probe)
    stats = Stats(cfg.stats_file)
    rows = dashboard.rows(snap, stats)
    return {"cfg": cfg, "snap": snap, "stats": stats, "rows": rows, "counts": dashboard.counts(rows),
            "now": snap.now, "last_sync": snap.state.meta.get("last_sync")}


def back(default: str = "overview"):
    target = request.form.get("next") or ""
    return redirect(target if target.startswith("/") and not target.startswith("//") else url_for(default))


def video_or_404(key: str):
    video = next((v for v in scan(config_mod.load().library) if v.key == key), None)
    if not video:
        abort(404)
    return video


# ---------- страницы ----------

@app.get("/")
def overview():
    ctx = context()
    rows, stats, cfg = ctx["rows"], ctx["stats"], ctx["cfg"]
    published = sorted((r for r in rows if r.status == "published" and r.stats and r.when), key=lambda r: r.when)
    bars = charts.views_by_video([{"key": r.key, "title": r.title, "when": r.when, "views": r.stats.views}
                                  for r in published])
    daily = [(datetime.fromisoformat(d["date"]).date(), d["views"]) for d in stats.daily]
    topics = dashboard.topics(rows)
    topic_chart = charts.hbars([(t.name, t.median, f"{t.name}\nмедиана {fmt.num(t.median)} · "
                                 f"{fmt.plural(t.count, 'ролик', 'ролика', 'роликов')} · всего {fmt.num(t.total)}")
                                for t in topics], "Медиана просмотров по темам") if len(topics) >= 2 else Markup("")
    kpis = dashboard.kpis(rows, stats, dashboard.today_in(cfg))
    upcoming = sorted((r for r in rows if r.status in ("scheduled", "queued")), key=lambda r: r.when)[:5]
    login = dashboard.login_state(cfg)
    return render_template(
        "overview.html", **ctx, page="overview", kpis=kpis, sparks=[charts.sparkline(k.trend) for k in kpis],
        bars=bars, daily_chart=charts.line(daily, "Просмотры канала по дням"), daily=stats.daily,
        topic_chart=topic_chart, topics=topics, top=dashboard.top_videos(rows), upcoming=upcoming,
        alerts=dashboard.alerts(ctx["snap"], rows, stats, login), until=dashboard.queue_until(rows))


@app.get("/videos")
def videos():
    ctx = context()
    status = request.args.get("status", "all")
    if status not in dict(dashboard.TABS):
        status = "all"
    q = request.args.get("q", "")
    sort = request.args.get("sort", "date")
    if sort not in dashboard.SORTS:
        sort = "date"
    desc = request.args.get("dir", "desc") != "asc"
    found = dashboard.filter_rows(ctx["rows"], status, q, sort, desc)
    shown, page, pages = dashboard.paginate(found, request.args.get("page", 1, type=int))
    return render_template("videos.html", **ctx, page="videos", status=status, q=q, sort=sort, desc=desc,
                           found=found, shown=shown, page_no=page, pages=pages, tabs=dashboard.TABS,
                           sorts=dashboard.SORTS)


@app.get("/video/<key>")
def video(key):
    ctx = context()
    row = next((r for r in ctx["rows"] if r.key == key), None)
    if not row:
        abort(404)
    growth = ctx["stats"].growth(row.video_id) if row.video_id else []
    growth_chart = charts.line([(datetime.fromisoformat(d).date(), v) for d, v in growth],
                               "Рост просмотров ролика по дням обновлений", width=720, height=200, dots=True)
    body = youtube.build_body(row.item.video, row.when, ctx["cfg"]) if row.status == "queued" else None
    return render_template("video.html", **ctx, page="videos", row=row, growth=growth, growth_chart=growth_chart,
                           body=body)


@app.get("/schedule")
def schedule(dry=None, n=3):
    ctx = context()
    snap, cfg = ctx["snap"], ctx["cfg"]
    return render_template("schedule.html", **ctx, page="schedule", weeks=dashboard.calendar(snap, ctx["rows"]),
                           until=dashboard.queue_until(ctx["rows"]), due=core.due(snap, cfg.days_ahead),
                           queued=[r for r in ctx["rows"] if r.status == "queued"], dry=dry, n=n,
                           last_autopilot=snap.state.meta.get("last_autopilot"))


@app.get("/settings")
def settings():
    ctx = context(use_probe=False)
    kind = request.args.get("kind", "")
    events = [e for e in ctx["snap"].state.events if not kind or e["kind"] == kind]
    return render_template("settings.html", **ctx, page="settings", login=dashboard.login_state(ctx["cfg"]),
                           events=events[:200], kind=kind)


# ---------- действия ----------

@app.post("/sync")
def sync():
    try:
        r = core.sync(config_mod.load(), interactive=False)
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
        return back()
    flash(f"Канал «{r['channel']}»: роликов {r['on_channel']}, совпало с библиотекой {r['matched']}, "
          f"обновлено записей {r['updated']}. Ещё не на канале: {r['not_on_channel']}.", "ok")
    if r["analytics"]["status"] != "ok":
        flash("Аналитика: " + r["analytics"]["note"], "warning")
    if r["not_in_library"]:
        flash("На канале, но не в библиотеке: " + "; ".join(r["not_in_library"][:10]), "warning")
    return back()


@app.post("/dry-run")
def dry_run():
    n = max(1, min(50, request.form.get("n", 3, type=int)))
    snap = core.snapshot(config_mod.load())
    return schedule(dry=core.dry_run(snap, n), n=n)


def _report(results: list[dict]) -> None:
    if not results:
        flash("В очереди нет роликов для загрузки.", "warning")
    for r in results:
        if "error" in r:
            flash(f"Ошибка загрузки «{r['title']}»: {r['error']}", "error")
        else:
            flash(f"Загружен «{r['title']}», выйдет {fmt.when(datetime.fromisoformat(r['publish_at']))}", "ok")


@app.post("/upload")
def upload():
    n = max(1, min(50, request.form.get("n", 1, type=int)))
    if request.form.get("confirm") != "yes":
        flash("Отметьте «Да, загрузить на YouTube» — без этого загрузка не начнётся.", "warning")
        return back("schedule")
    try:
        _report(core.upload_next(config_mod.load(), n, interactive=False))
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
    return back("schedule")


@app.post("/autopilot")
def autopilot():
    if request.form.get("confirm") != "yes":
        flash("Отметьте «Да, загрузить на YouTube» — без этого автопилот не запустится.", "warning")
        return back("schedule")
    try:
        r = core.autopilot(config_mod.load(), yes=True)
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
        return back("schedule")
    if not r["due"]:
        flash(f"Автопилот: на ближайшие {r['days']} дн. загружать нечего.", "ok")
    if r["uploaded"]:
        _report(r["uploaded"])
    return back("schedule")


@app.post("/video/<key>/upload")
def video_upload(key):
    if request.form.get("confirm") != "yes":
        flash("Отметьте «Да, загрузить на YouTube» — без этого загрузка не начнётся.", "warning")
        return redirect(url_for("video", key=key))
    try:
        _report([core.upload_one(config_mod.load(), key)])
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
    return redirect(url_for("video", key=key))


@app.post("/video/<key>/skip")
def video_skip(key):
    try:
        core.skip(config_mod.load(), key, request.form.get("reason", ""))
        flash("Ролик убран из очереди — файлы остались на месте. Вернуть можно здесь же.", "ok")
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
    return redirect(url_for("video", key=key))


@app.post("/video/<key>/unskip")
def video_unskip(key):
    try:
        core.unskip(config_mod.load(), key)
        flash("Ролик вернулся в очередь.", "ok")
    except KNOWN_ERRORS as exc:
        flash(str(exc), "error")
    return redirect(url_for("video", key=key))


# ---------- файлы ----------

@app.get("/thumb/<key>.jpg")
def thumb(key):
    video = video_or_404(key)
    path = media.thumbnail(video.file, key, config_mod.load().cache_dir) if video.file else None
    if not path:
        abort(404)
    return send_file(path, mimetype="image/jpeg", max_age=3600)


@app.get("/media/<key>")
def media_file(key):
    video = video_or_404(key)
    if not video.file:
        abort(404)
    return send_file(video.file, mimetype="video/mp4", conditional=True)  # с Range: плеер перематывает


@app.errorhandler(404)
def not_found(_):
    return render_template("message.html", cfg=config_mod.load(), page="", title="Не найдено",
                           text="Такой страницы или ролика нет."), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("AUTOPILOT_PORT", 5000)), debug=False)
