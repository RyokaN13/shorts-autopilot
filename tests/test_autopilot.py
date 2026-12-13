"""Проверки без сети и без YouTube: расписание, чередование тем, правила текстов, тело запроса,
исключение роликов, статистика, графики, автопилот, демо-режим и все страницы."""
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from autopilot import charts, core, dashboard, fmt
from autopilot.checks import check
from autopilot.config import Config, Slot
from autopilot.core import match_channel
from autopilot.library import Video
from autopilot.planner import build_queue, next_slots, rotate
from autopilot.state import State
from autopilot.stats import Stats, VideoStats
from autopilot.youtube import build_body, iso_duration


def cfg(tmp_path: Path, **kw) -> Config:
    return Config(path=tmp_path / "config.yaml", channel="test", library=tmp_path / "lib",
                  state_file=tmp_path / "state.json", secrets_dir=tmp_path / "secrets",
                  timezone="Europe/Moscow", slots=[Slot(0, "18:00"), Slot(2, "18:00"), Slot(4, "18:00")],
                  start_date=None, category_id="22", made_for_kids=False, cache_dir=tmp_path / ".cache", **kw)


def video(key, topic="", title=None, description="Описание #shorts", file=True, tmp=None):
    f = None
    if file and tmp is not None:
        f = tmp / f"{key}.mp4"
        f.write_bytes(b"x")
    return Video(key=key, folder=Path(key), file=f, title=title or f"Ролик {key}",
                 description=description, topic=topic)


def library(root: Path, keys: list[str]) -> None:
    """Папка с роликами на диске: для core.snapshot и страниц."""
    for k in keys:
        d = root / k
        d.mkdir(parents=True)
        (d / "video.mp4").write_bytes(b"x")
        (d / "title.txt").write_text(f"Ролик {k}", encoding="utf-8")
        (d / "description.txt").write_text("Описание #shorts", encoding="utf-8")


# пятница, 11 декабря 2026, 20:00 по Москве — пятничный слот 18:00 уже прошёл
NOW = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)


# ---------- расписание ----------

def test_slots_follow_schedule(tmp_path):
    s = next_slots(cfg(tmp_path), NOW, 4)
    assert [d.strftime("%a %d %H:%M") for d in s] == [
        "Mon 14 18:00", "Wed 16 18:00", "Fri 18 18:00", "Mon 21 18:00"]


def test_slot_too_close_is_skipped(tmp_path):
    # 17:30 по Москве в понедельник: слот 18:00 ближе часа — берётся среда
    c = cfg(tmp_path)
    monday = datetime(2026, 12, 14, 14, 30, tzinfo=timezone.utc)
    q = build_queue([video("a", tmp=tmp_path)], {"a": []}, State(c.state_file), c, monday)
    assert q[0].publish_at.weekday() == 2


def test_rotation_keeps_same_topic_apart():
    vs = [Video("1", Path("1"), None, "t", "d", "напитки"),
          Video("2", Path("2"), None, "t", "d", "напитки"),
          Video("3", Path("3"), None, "t", "d", "выпечка")]
    assert [v.key for v in rotate(vs)] == ["1", "3", "2"]


def test_uploaded_are_not_planned_again_and_free_slot_is_filled(tmp_path):
    # a загружен на пятницу 18-го; b занимает свободный понедельник 14-го, пятница 18-го занята
    c = cfg(tmp_path)
    st = State(c.state_file)
    st.record("a", "VID1", "Ролик a", datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc))
    vs = [video("a", tmp=tmp_path), video("b", tmp=tmp_path), video("c", tmp=tmp_path), video("d", tmp=tmp_path)]
    q = build_queue(vs, {k: [] for k in "abcd"}, st, c, NOW)
    assert [(i.video.key, i.status) for i in q] == [("a", "uploaded"), ("b", "planned"), ("c", "planned"),
                                                    ("d", "planned")]
    assert [i.publish_at.strftime("%a %d") for i in q[1:]] == ["Mon 14", "Wed 16", "Mon 21"]


def test_day_with_published_video_gets_no_second(tmp_path):
    # в понедельник 14-го в 10:00 ролик уже вышел — слот 18:00 этого дня не занимаем
    c = cfg(tmp_path)
    st = State(c.state_file)
    st.record("a", "VID1", "Ролик a", datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc))
    monday_noon = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
    q = build_queue([video("a", tmp=tmp_path), video("b", tmp=tmp_path)], {"a": [], "b": []}, st, c, monday_noon)
    assert q[1].publish_at.strftime("%a %d") == "Wed 16"


def test_errors_block_video(tmp_path):
    c = cfg(tmp_path)
    bad = video("bad", title="Заголовок <с ошибкой>", tmp=tmp_path)
    q = build_queue([bad], {"bad": check(bad, Counter())}, State(c.state_file), c, NOW)
    assert q[0].status == "blocked"


# ---------- проверки и тело запроса ----------

@pytest.mark.parametrize("title,description,expected", [
    ("x" * 101, "ок", "длиннее 100"),
    ("ок", "#a " * 16, "хештегов"),
    ("", "ок", "нет названия"),
])
def test_checks(tmp_path, title, description, expected):
    v = video("v", title=title or " ", description=description, tmp=tmp_path)
    v.title = title
    texts = [i.text for i in check(v, Counter()) if i.level == "error"]
    assert any(expected in t for t in texts)


def test_missing_file_is_error():
    assert any("mp4" in i.text for i in check(video("v", file=False), Counter()))


def test_probe_result_gives_shorts_warnings(tmp_path):
    v = video("v", tmp=tmp_path)
    texts = [i.text for i in check(v, Counter(), {"width": 1920, "height": 1080, "duration": 200})]
    assert any("горизонтальное" in t for t in texts) and any("3 минут" in t for t in texts)


def test_body_is_private_with_publish_at(tmp_path):
    c = cfg(tmp_path)
    when = datetime(2026, 12, 14, 18, 0).astimezone(timezone.utc)
    body = build_body(video("a", tmp=tmp_path), when, c)
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"].endswith(".000Z")
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert "tags" not in body["snippet"]


@pytest.mark.parametrize("value,seconds", [("PT25S", 25), ("PT1M5S", 65), ("PT1H", 3600), ("P1DT1S", 86401),
                                           ("", 0), ("garbage", 0)])
def test_iso_duration(value, seconds):
    assert iso_duration(value) == seconds


def test_match_channel_ignores_hashtags_quotes_case_and_spaces():
    lib = [Video("1", Path("1"), None, 'Попросил ИИ "убрать воду"', "d"),
           Video("2", Path("2"), None, "Ещё пять минут", "d")]
    channel = [{"id": "A", "title": "попросил ии «убрать  воду» #ии #шортс", "privacy": "public", "when": None},
               {"id": "B", "title": "Совсем другой ролик", "privacy": "public", "when": None}]
    pairs, rest = match_channel(lib, channel)
    assert [(v.key, c["id"]) for v, c in pairs] == [("1", "A")]
    assert [c["id"] for c in rest] == ["B"]


# ---------- исключение роликов ----------

def test_skipped_video_leaves_queue_and_next_takes_its_slot(tmp_path):
    c = cfg(tmp_path)
    st = State(c.state_file)
    st.skip("a", "не получился")
    st.save()
    st = State(c.state_file)  # перечитываем: исключение сохраняется в state.json
    q = build_queue([video("a", tmp=tmp_path), video("b", tmp=tmp_path)], {"a": [], "b": []}, st, c, NOW)
    assert [(i.video.key, i.status) for i in q] == [("b", "planned"), ("a", "skipped")]
    assert q[0].publish_at.strftime("%a %d") == "Mon 14"


def test_core_skip_unskip_and_journal(tmp_path):
    c = cfg(tmp_path)
    library(c.library, ["a", "b"])
    core.skip(c, "a", "переснять")
    assert State(c.state_file).skipped["a"].reason == "переснять"
    with pytest.raises(KeyError):
        core.skip(c, "нет-такого")
    core.unskip(c, "a")
    st = State(c.state_file)
    assert "a" not in st.skipped
    assert [e["kind"] for e in st.events] == ["skip", "skip"]
    with pytest.raises(KeyError):
        core.unskip(c, "a")


def test_uploaded_video_cannot_be_skipped(tmp_path):
    c = cfg(tmp_path)
    library(c.library, ["a"])
    st = State(c.state_file)
    st.record("a", "VID", "Ролик a", NOW)
    with pytest.raises(ValueError):
        core.skip(c, "a")


# ---------- автопилот и демо ----------

def test_due_takes_only_slots_within_days(tmp_path):
    c = cfg(tmp_path)
    library(c.library, ["a", "b", "c", "d"])
    snap = core.snapshot(c, now=NOW, use_probe=False)
    # слоты: пн 14, ср 16, пт 18, пн 21 — за 7 дней от пятницы 11-го успевают три
    assert [i.video.key for i in core.due(snap, 7)] == ["a", "b", "c"]
    assert core.due(snap, 2) == []


def test_autopilot_without_yes_uploads_nothing(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    library(c.library, ["a"])
    monkeypatch.setattr(core.youtube, "upload", lambda *a: pytest.fail("загрузки быть не должно"))
    monkeypatch.setattr(core.media, "probe_all", lambda files, cache_dir: {})  # файл-заглушка, не видео
    r = core.autopilot(c, days=30)
    assert r["dry"] and [i.video.key for i in r["due"]] == ["a"] and r["uploaded"] == []


def test_upload_items_records_and_logs(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    library(c.library, ["a", "b"])
    monkeypatch.setattr(core.youtube, "upload", lambda creds, v, body: f"ID-{v.key}")
    snap = core.snapshot(c, now=NOW, use_probe=False)
    results = core.upload_items(snap, snap.planned, creds=None)
    st = State(c.state_file)
    assert [r["video_id"] for r in results] == ["ID-a", "ID-b"]
    assert set(st.uploaded) == {"a", "b"} and [e["kind"] for e in st.events] == ["upload", "upload"]


def test_upload_error_stops_and_is_logged(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    library(c.library, ["a", "b"])

    def boom(*a):
        raise RuntimeError("quotaExceeded")
    monkeypatch.setattr(core.youtube, "upload", boom)
    snap = core.snapshot(c, now=NOW, use_probe=False)
    results = core.upload_items(snap, snap.planned, creds=None)
    assert len(results) == 1 and "quotaExceeded" in results[0]["error"]
    assert State(c.state_file).events[0]["kind"] == "error"


def test_demo_blocks_youtube(tmp_path, monkeypatch):
    c = cfg(tmp_path, demo=True)
    library(c.library, ["a"])
    monkeypatch.setattr(core.youtube, "credentials", lambda *a, **k: pytest.fail("к Google обращаться нельзя"))
    for call in (lambda: core.sync(c), lambda: core.upload_next(c, 1), lambda: core.upload_one(c, "a"),
                 lambda: core.autopilot(c, yes=True)):
        with pytest.raises(core.DemoMode):
            call()


# ---------- статистика и страница ----------

def make_stats(path: Path) -> Stats:
    s = Stats(path)
    s.fetched_at = "2026-12-11T10:00:00+00:00"
    s.channel = {"title": "test", "subscribers": 54, "views": 1000, "videos": 3}
    s.videos = {"V1": VideoStats(views=100, likes=5, comments=1, duration=30, avg_view_pct=80.0),
                "V2": VideoStats(views=300, likes=10, comments=0, duration=30, avg_view_pct=100.0),
                "V3": VideoStats(views=200, likes=4, comments=0, duration=30)}
    return s


def test_stats_history_and_growth(tmp_path):
    s = make_stats(tmp_path / "stats.json")
    s.remember_day("2026-12-10")
    s.videos["V1"].views = 150
    s.channel["subscribers"] = 60
    s.remember_day("2026-12-11")
    s.save()
    s = Stats(tmp_path / "stats.json")
    assert s.growth("V1") == [("2026-12-10", 100), ("2026-12-11", 150)]
    assert s.channel_history["2026-12-11"]["subscribers"] == 60


def test_kpis(tmp_path):
    c = cfg(tmp_path)
    library(c.library, ["a", "b", "c"])
    st = State(c.state_file)
    for k, vid in zip("abc", ("V1", "V2", "V3")):
        st.record(k, vid, f"Ролик {k}", NOW - timedelta(days=3), source="channel", privacy="public", save=False)
    st.save()
    snap = core.snapshot(c, now=NOW, use_probe=False)
    stats = make_stats(tmp_path / "stats.json")
    rows = dashboard.rows(snap, stats)
    k = {x.label: x for x in dashboard.kpis(rows, stats, NOW.date())}
    assert k["Медиана на ролик"].value == "200"
    assert k["Лайки и комментарии"].value == "20"
    assert k["Вовлечённость"].value == fmt.pct(20 / 600)
    assert k["Средний досмотр"].value == fmt.pct((80 * 100 + 100 * 300) / 400 / 100, 0)  # взвешено по просмотрам
    assert [r.status for r in rows] == ["published"] * 3


def test_status_after_publish_time_without_sync(tmp_path):
    c = cfg(tmp_path)
    library(c.library, ["a"])
    st = State(c.state_file)
    st.record("a", "VID", "Ролик a", NOW - timedelta(hours=2))  # загружен сервисом, время выхода прошло
    snap = core.snapshot(c, now=NOW, use_probe=False)
    assert dashboard.rows(snap, Stats(tmp_path / "stats.json"))[0].label == "вышел по расписанию"


def test_filter_sort_paginate(tmp_path):
    c = cfg(tmp_path)
    library(c.library, [f"{i:03d}" for i in range(120)])
    snap = core.snapshot(c, now=NOW, use_probe=False)
    rows = dashboard.rows(snap, Stats(tmp_path / "stats.json"))
    shown, page, pages = dashboard.paginate(dashboard.filter_rows(rows, "queued", "", "date", False), 3)
    assert (len(shown), page, pages) == (20, 3, 3)
    assert [r.key for r in dashboard.filter_rows(rows, q="ролик 007")] == ["007"]


def test_charts_render_svg():
    items = [{"key": f"k{i}", "title": f"Ролик {i}", "when": NOW + timedelta(days=i), "views": i * 10}
             for i in range(1, 121)]
    svg = str(charts.views_by_video(items))
    assert svg.startswith("<svg") and svg.count('class="bar"') == 120 and "медиана" in svg
    line = str(charts.line([(NOW.date() + timedelta(days=i), i) for i in range(30)], "тест"))
    assert line.count("data-tip") == 30
    assert charts.line([(NOW.date(), 1)], "одна точка") == ""
    assert charts.nice_ticks(6940) == [0, 2000, 4000, 6000, 8000]


def test_fmt():
    assert fmt.num(62947) == "62 947"
    assert fmt.compact(141_000) == "141 тыс."
    assert fmt.plural(21, "ролик", "ролика", "роликов") == "21 ролик"
    assert fmt.plural(12, "ролик", "ролика", "роликов") == "12 роликов"
    assert fmt.duration(65) == "1:05"


def test_all_pages_render(tmp_path, monkeypatch):
    lib = tmp_path / "lib"
    library(lib, ["001-a", "002-b"])
    (tmp_path / "config.yaml").write_text(
        "demo: true\nchannel: test\nlibrary: lib\nstate_file: state.json\n"
        "slots:\n  - {day: mon, time: '18:00'}\n", encoding="utf-8")
    monkeypatch.setenv("AUTOPILOT_CONFIG", str(tmp_path / "config.yaml"))
    from app import app
    client = app.test_client()
    for url in ("/", "/videos", "/videos?status=queued&sort=views&dir=asc&q=001", "/video/001-a",
                "/schedule", "/settings", "/settings?kind=skip"):
        r = client.get(url)
        assert r.status_code == 200, url
        assert "Демо-данные" in r.get_data(as_text=True)
    assert client.get("/video/нет").status_code == 404
    assert client.post("/dry-run", data={"n": 1}).status_code == 200
    r = client.post("/sync", data={"next": "/"}, follow_redirects=True)
    assert "это демо" in r.get_data(as_text=True).lower()
    r = client.post("/video/001-a/skip", data={"reason": "тест"}, follow_redirects=True)
    assert "skipped" in json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))


def test_sync_with_analytics(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    library(c.library, ["a", "b"])
    channel = [{"id": "VA", "title": "Ролик a #shorts", "privacy": "public", "when": "2026-11-02T15:00:00Z",
                "views": 500, "likes": 20, "comments": 2, "duration": 31}]
    monkeypatch.setattr(core.youtube, "credentials", lambda *a, **k: object())
    monkeypatch.setattr(core.youtube, "channel_videos", lambda creds: ({"title": "test", "subscribers": 5,
                                                                        "views": 500, "videos": 1}, channel))
    monkeypatch.setattr(core.youtube, "has_analytics", lambda creds: True)
    asked = {}

    def analytics(creds, start, end):
        asked["start"] = start
        return ([{"date": "2026-12-10", "views": 40, "minutes": 9.5, "subs": 1}],
                {"VA": {"avg_view_pct": 91.5, "avg_view_sec": 28.4, "minutes": 120.0}})
    monkeypatch.setattr(core.youtube, "analytics", analytics)
    r = core.sync(c, interactive=False)
    assert (r["matched"], r["not_on_channel"], r["analytics"]["status"]) == (1, 1, "ok")
    assert asked["start"].isoformat() == "2026-11-02"  # с выхода самого раннего ролика
    # в подписи — последний день с данными, а не сегодняшний (Analytics отстаёт)
    assert r["analytics"]["note"].startswith("2026-11-02 — 2026-12-10")
    s = Stats(c.stats_file)
    assert s.videos["VA"].avg_view_pct == 91.5 and s.daily[0]["views"] == 40
    st = State(c.state_file)
    assert st.uploaded["a"].video_id == "VA" and st.events[0]["kind"] == "sync"


def test_sync_without_analytics_scope_keeps_working(tmp_path, monkeypatch):
    c = cfg(tmp_path)
    library(c.library, ["a"])
    monkeypatch.setattr(core.youtube, "credentials", lambda *a, **k: object())
    monkeypatch.setattr(core.youtube, "channel_videos", lambda creds: ({"title": "t"}, []))
    monkeypatch.setattr(core.youtube, "has_analytics", lambda creds: False)
    r = core.sync(c, interactive=False)
    assert r["analytics"]["status"] == "no_scope" and "login" in r["analytics"]["note"]
