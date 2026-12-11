"""Проверки без сети и без YouTube: расписание, чередование тем, правила текстов, тело запроса."""
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest

from autopilot.checks import check
from autopilot.core import match_channel
from autopilot.config import Config, Slot
from autopilot.library import Video
from autopilot.planner import build_queue, next_slots, rotate
from autopilot.state import State
from autopilot.youtube import build_body


def cfg(tmp_path: Path) -> Config:
    return Config(path=tmp_path / "config.yaml", channel="test", library=tmp_path,
                  state_file=tmp_path / "state.json", secrets_dir=tmp_path / "secrets",
                  timezone="Europe/Moscow", slots=[Slot(0, "18:00"), Slot(2, "18:00"), Slot(4, "18:00")],
                  start_date=None, category_id="22", made_for_kids=False)


def video(key, topic="", title=None, description="Описание #shorts", file=True, tmp=None):
    f = None
    if file and tmp is not None:
        f = tmp / f"{key}.mp4"
        f.write_bytes(b"x")
    return Video(key=key, folder=Path(key), file=f, title=title or f"Ролик {key}",
                 description=description, topic=topic)


# пятница, 11 декабря 2026, 20:00 по Москве — пятничный слот 18:00 уже прошёл
NOW = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)


def test_slots_follow_schedule(tmp_path):
    s = next_slots(cfg(tmp_path), NOW, 4)
    assert [d.strftime("%a %d %H:%M") for d in s] == [
        "Mon 14 18:00", "Wed 16 18:00", "Fri 18 18:00", "Mon 21 18:00"]


def test_slot_too_close_is_skipped(tmp_path):
    # 17:30 по Москве в понедельник: слот 18:00 ближе часа — берётся среда
    c = cfg(tmp_path)
    monday = datetime(2026, 12, 14, 14, 30, tzinfo=timezone.utc)
    st = State(c.state_file)
    q = build_queue([video("a", tmp=tmp_path)], {"a": []}, st, c, monday)
    assert q[0].publish_at.weekday() == 2


def test_rotation_keeps_same_topic_apart():
    vs = [Video("1", Path("1"), None, "t", "d", "напитки"),
          Video("2", Path("2"), None, "t", "d", "напитки"),
          Video("3", Path("3"), None, "t", "d", "выпечка")]
    assert [v.key for v in rotate(vs)] == ["1", "3", "2"]


def test_uploaded_are_not_planned_again(tmp_path):
    c = cfg(tmp_path)
    st = State(c.state_file)
    st.record("a", "VID1", "Ролик a", datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc))
    vs = [video("a", tmp=tmp_path), video("b", tmp=tmp_path)]
    q = build_queue(vs, {"a": [], "b": []}, st, c, NOW)
    assert [(i.video.key, i.status) for i in q] == [("a", "uploaded"), ("b", "planned")]
    assert q[1].publish_at > q[0].publish_at  # очередь продолжается после последнего загруженного


def test_errors_block_video(tmp_path):
    c = cfg(tmp_path)
    bad = video("bad", title="Заголовок <с ошибкой>", tmp=tmp_path)
    issues = {"bad": check(bad, Counter(), use_probe=False)}
    q = build_queue([bad], issues, State(c.state_file), c, NOW)
    assert q[0].status == "blocked"


@pytest.mark.parametrize("title,description,expected", [
    ("x" * 101, "ок", "длиннее 100"),
    ("ок", "#a " * 16, "хештегов"),
    ("", "ок", "нет названия"),
])
def test_checks(tmp_path, title, description, expected):
    v = video("v", title=title or " ", description=description, tmp=tmp_path)
    v.title = title
    texts = [i.text for i in check(v, Counter(), use_probe=False) if i.level == "error"]
    assert any(expected in t for t in texts)


def test_missing_file_is_error():
    v = video("v", file=False)
    assert any("mp4" in i.text for i in check(v, Counter(), use_probe=False))


def test_body_is_private_with_publish_at(tmp_path):
    c = cfg(tmp_path)
    when = datetime(2026, 12, 14, 18, 0).astimezone(timezone.utc)
    body = build_body(video("a", tmp=tmp_path), when, c)
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"].endswith(".000Z")
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert "tags" not in body["snippet"]


def test_match_channel_ignores_hashtags_quotes_case_and_spaces():
    lib = [Video("1", Path("1"), None, 'Попросил ИИ "убрать воду"', "d"),
           Video("2", Path("2"), None, "Ещё пять минут", "d")]
    channel = [{"id": "A", "title": "попросил ии «убрать  воду» #ии #шортс", "privacy": "public", "when": None},
               {"id": "B", "title": "Совсем другой ролик", "privacy": "public", "when": None}]
    pairs, rest = match_channel(lib, channel)
    assert [(v.key, c["id"]) for v, c in pairs] == [("1", "A")]
    assert [c["id"] for c in rest] == ["B"]


def test_skipped_video_leaves_queue_and_next_takes_its_slot(tmp_path):
    c = cfg(tmp_path)
    st = State(c.state_file)
    st.skip("a", "не получился")
    st.save()
    st = State(c.state_file)  # перечитываем: исключение сохраняется в state.json
    q = build_queue([video("a", tmp=tmp_path), video("b", tmp=tmp_path)], {"a": [], "b": []}, st, c, NOW)
    assert [(i.video.key, i.status) for i in q] == [("b", "planned"), ("a", "skipped")]
    assert q[0].publish_at.strftime("%a %d") == "Mon 14"
