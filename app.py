"""Локальная страница: очередь публикаций, проверка, пробный прогон, загрузка.

Запуск: python app.py → http://127.0.0.1:5000
"""
import json
import os
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for

from autopilot import config as config_mod
from autopilot import core
from autopilot.__main__ import when
from autopilot.youtube import LoginNeeded

app = Flask(__name__)
app.secret_key = "local-only"  # только для flash-сообщений; страница слушает 127.0.0.1
app.jinja_env.filters["when"] = when
app.jinja_env.filters["pretty"] = lambda body: json.dumps(body, ensure_ascii=False, indent=2)


@app.template_filter("short")
def short_path(path: Path) -> str:
    """Путь от корня проекта, если папка внутри него, — без лишних подробностей о машине."""
    try:
        return path.relative_to(config_mod.ROOT).as_posix()
    except ValueError:
        return path.name


def page(dry=None, n=3):
    cfg = config_mod.load()
    snap = core.snapshot(cfg)
    return render_template("index.html", snap=snap, cfg=cfg, dry=dry, n=n)


@app.get("/")
def index():
    return page()


@app.post("/dry-run")
def dry_run():
    n = max(1, int(request.form.get("n", 3)))
    snap = core.snapshot(config_mod.load())
    return page(dry=core.dry_run(snap, n), n=n)


@app.post("/sync")
def sync():
    try:
        r = core.sync(config_mod.load())
    except LoginNeeded as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Канал «{r['channel']}»: роликов {r['on_channel']}, совпало с библиотекой {r['matched']}, "
          f"обновлено {r['updated']}. Ещё не на канале: {r['not_on_channel']}.", "ok")
    if r["not_in_library"]:
        flash("На канале, но не в библиотеке: " + "; ".join(r["not_in_library"][:10]), "warning")
    return redirect(url_for("index"))


@app.post("/upload")
def upload():
    n = max(1, int(request.form.get("n", 1)))
    if request.form.get("confirm") != "yes":
        flash("Отметьте «Да, загрузить на YouTube» — без этого загрузка не начнётся.", "warning")
        return redirect(url_for("index"))
    try:
        results = core.upload_next(config_mod.load(), n)
    except LoginNeeded as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    if not results:
        flash("В очереди нет роликов для загрузки.", "warning")
    for r in results:
        if "error" in r:
            flash(f"Ошибка загрузки «{r['title']}»: {r['error']}", "error")
        else:
            flash(f"Загружен «{r['title']}», выйдет {r['publish_at'][:16].replace('T', ' ')}", "ok")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("AUTOPILOT_PORT", 5000)), debug=False)
