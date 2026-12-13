"""Графики — SVG, собранные на сервере, без JavaScript-библиотек.

Правила оформления: одна серия — один цвет (#338ced, проверен на тёмной панели), столбцы
не толще 24 px с зазором 2 px и скруглением 4 px только сверху, линия 2 px, сетка — волосяная
и приглушённая, подписи — цветом текста, а не серии. Подсказки — атрибут data-tip:
static/app.js показывает их при наведении и фокусе с клавиатуры. Значения, которых нет
в подписях, есть в таблице под графиком или в таблице роликов.
"""
import math
import statistics
from datetime import date
from html import escape

from markupsafe import Markup

from . import fmt

PAD_L, PAD_R, PAD_T, PAD_B = 52, 16, 22, 30


def nice_ticks(vmax: float, n: int = 4) -> list[float]:
    """Круглые деления оси от нуля: 0, 500, 1000, 1500…"""
    if vmax <= 0:
        return [0, 1]
    raw = vmax / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    top = math.ceil(vmax / step - 1e-9) * step
    return [round(i * step, 6) for i in range(int(round(top / step)) + 1)]


def _tick(v: float, vmax: float) -> str:
    return fmt.compact(v) if vmax >= 10_000 else fmt.num(v)


def _bar_path(x: float, y: float, w: float, h: float) -> str:
    """Столбец со скруглёнными верхними углами и прямым низом (у оси)."""
    r = min(4, w / 2, h)
    return (f"M{x:.1f},{y + h:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}"
            f"H{x + w - r:.1f}Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{y + h:.1f}Z")


def _svg(width: int, height: int, label: str, body: list[str]) -> Markup:
    return Markup(f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}" '
                  f'preserveAspectRatio="xMidYMid meet">{"".join(body)}</svg>')


def _y_axis(ticks: list[float], y_of, width: int) -> list[str]:
    out = []
    for t in ticks:
        y = y_of(t)
        out.append(f'<line class="grid{" base" if t == 0 else ""}" x1="{PAD_L}" x2="{width - PAD_R}" '
                   f'y1="{y:.1f}" y2="{y:.1f}"/>')
        out.append(f'<text class="tick" x="{PAD_L - 8}" y="{y + 4:.1f}" text-anchor="end">{_tick(t, ticks[-1])}</text>')
    return out


def _month_ticks(dates: list[date], x_of) -> list[str]:
    """Подпись месяца у первой точки каждого месяца; слишком близкие подписи пропускаются."""
    out, last_x, prev = [], -999.0, None
    for i, d in enumerate(dates):
        key = (d.year, d.month)
        if key != prev:
            x = x_of(i)
            if x - last_x > 46:
                name = fmt.MONTHS[d.month - 1] + (f" {d.year}" if d.month == 1 or not out else "")
                out.append(f'<text class="tick" x="{x:.1f}" y="__Y__">{name}</text>')
                last_x = x
            prev = key
    return out


def views_by_video(items: list[dict], width: int = 960, height: int = 260) -> Markup:
    """Просмотры каждого вышедшего ролика по дате выхода.
    items: [{key, title, when (datetime), views}] в порядке выхода. Пунктир — медиана,
    её подпись — справа за полем графика, чтобы не спорить со столбцами."""
    if not items:
        return Markup("")
    n = len(items)
    vmax = max(i["views"] for i in items)
    ticks = nice_ticks(vmax)
    ref_w = 92  # место под подпись медианы
    plot_w, plot_h = width - PAD_L - PAD_R - ref_w, height - PAD_T - PAD_B
    y_of = lambda v: PAD_T + plot_h * (1 - v / ticks[-1])
    band = plot_w / n
    bar_w = max(1.0, min(24.0, band - 2))
    x_of = lambda i: PAD_L + band * i + (band - bar_w) / 2

    right = PAD_L + plot_w
    body = _y_axis(ticks, y_of, width - ref_w)
    top_i = max(range(n), key=lambda i: items[i]["views"])
    for i, it in enumerate(items):
        x, y = x_of(i), y_of(it["views"])
        h = max(PAD_T + plot_h - y, 1.0)
        tip = f'{it["title"]}\n{fmt.day(it["when"], year=True)} · {fmt.num(it["views"])} просмотров'
        body.append(f'<a href="/video/{escape(it["key"])}" class="mark" data-tip="{escape(tip)}" '
                    f'aria-label="{escape(tip)}">'
                    f'<rect class="hit" x="{PAD_L + band * i:.1f}" y="{PAD_T}" width="{band:.1f}" height="{plot_h}"/>'
                    f'<path class="bar" d="{_bar_path(x, PAD_T + plot_h - h, bar_w, h)}"/></a>')
    # подпись только у самого просматриваемого ролика
    tx = min(max(x_of(top_i) + bar_w / 2, PAD_L + 30), right - 30)
    body.append(f'<text class="value" x="{tx:.1f}" y="{y_of(items[top_i]["views"]) - 6:.1f}" '
                f'text-anchor="middle">{fmt.num(items[top_i]["views"])}</text>')
    med = statistics.median(i["views"] for i in items)
    ym = y_of(med)
    body.append(f'<line class="ref" x1="{PAD_L}" x2="{right + 6:.1f}" y1="{ym:.1f}" y2="{ym:.1f}"/>'
                f'<text class="ref-label" x="{right + 10:.1f}" y="{ym - 2:.1f}">медиана</text>'
                f'<text class="ref-label" x="{right + 10:.1f}" y="{ym + 13:.1f}">{fmt.num(med)}</text>')
    body += [t.replace("__Y__", str(height - 8)) for t in _month_ticks([i["when"].date() for i in items],
                                                                       lambda i: x_of(i))]
    return _svg(width, height, f"Просмотры {n} роликов по дате выхода", body)


def line(points: list[tuple[date, float]], label: str, unit: str = "просмотров",
         width: int = 960, height: int = 240, dots: bool = False) -> Markup:
    """Линия по дням с заливкой 10 %. Каждая дата — полоса-мишень с подсказкой (перекрестие по X)."""
    if len(points) < 2:
        return Markup("")
    n = len(points)
    vmax = max(v for _, v in points)
    ticks = nice_ticks(vmax)
    plot_w, plot_h = width - PAD_L - PAD_R, height - PAD_T - PAD_B
    y_of = lambda v: PAD_T + plot_h * (1 - v / ticks[-1])
    x_of = lambda i: PAD_L + plot_w * i / (n - 1)
    body = _y_axis(ticks, y_of, width)
    xy = [(x_of(i), y_of(v)) for i, (_, v) in enumerate(points)]
    path = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    base = PAD_T + plot_h
    body.append(f'<path class="area" d="{path}L{xy[-1][0]:.1f},{base}L{xy[0][0]:.1f},{base}Z"/>')
    body.append(f'<path class="line" d="{path}"/>')
    band = plot_w / (n - 1)
    for i, ((d, v), (x, y)) in enumerate(zip(points, xy)):
        tip = f"{fmt.day(d, year=True)}\n{fmt.num(v)} {unit}"
        body.append(f'<g class="mark" tabindex="0" data-tip="{escape(tip)}" aria-label="{escape(tip)}">'
                    f'<rect class="hit" x="{x - band / 2:.1f}" y="{PAD_T}" width="{band:.1f}" height="{plot_h}"/>'
                    f'<line class="cross" x1="{x:.1f}" x2="{x:.1f}" y1="{PAD_T}" y2="{base}"/>'
                    f'<circle class="{"dot" if dots and n <= 20 else "hover-dot"}" cx="{x:.1f}" cy="{y:.1f}" r="4"/></g>')
    x, y = xy[-1]
    body.append(f'<circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="4"/>')
    body.append(f'<text class="value" x="{x - 8:.1f}" y="{y - 10:.1f}" text-anchor="end">{fmt.num(points[-1][1])}</text>')
    body += [t.replace("__Y__", str(height - 8)) for t in _month_ticks([d for d, _ in points], x_of)]
    return _svg(width, height, label, body)


def hbars(rows: list[tuple[str, float, str]], label: str, width: int = 460) -> Markup:
    """Горизонтальные столбцы: (подпись, значение, подсказка). Значение — у конца столбца."""
    if not rows:
        return Markup("")
    row_h, bar_h, label_w = 34, 16, 150
    height = row_h * len(rows) + 8
    vmax = max(v for _, v, _ in rows) or 1
    plot_w = width - label_w - 70
    body = []
    for i, (name, v, tip) in enumerate(rows):
        y = 6 + i * row_h
        w = max(plot_w * v / vmax, 2)
        r = min(4, bar_h / 2, w / 2)
        x0 = label_w
        d = (f"M{x0},{y}H{x0 + w - r:.1f}Q{x0 + w:.1f},{y} {x0 + w:.1f},{y + r:.1f}"
             f"V{y + bar_h - r:.1f}Q{x0 + w:.1f},{y + bar_h} {x0 + w - r:.1f},{y + bar_h}H{x0}Z")
        short = name if len(name) <= 20 else name[:19] + "…"
        body.append(f'<g class="mark" tabindex="0" data-tip="{escape(tip)}" aria-label="{escape(tip)}">'
                    f'<rect class="hit" x="0" y="{y - 8}" width="{width}" height="{row_h}"/>'
                    f'<text class="cat" x="{label_w - 10}" y="{y + 12}" text-anchor="end">{escape(short)}</text>'
                    f'<path class="bar" d="{d}"/>'
                    f'<text class="value" x="{x0 + w + 8:.1f}" y="{y + 12}">{fmt.num(v)}</text></g>')
    return _svg(width, height, label, body)


def sparkline(values: list[float], width: int = 120, height: int = 32) -> Markup:
    """Маленькая линия тренда для плитки показателя; точка — последнее значение."""
    if len(values) < 2:
        return Markup("")
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    xy = [(3 + (width - 10) * i / (len(values) - 1), 5 + (height - 10) * (1 - (v - lo) / span))
          for i, v in enumerate(values)]
    path = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    x, y = xy[-1]
    return Markup(f'<svg class="spark" viewBox="0 0 {width} {height}" aria-hidden="true">'
                  f'<path class="line" d="{path}"/><circle class="dot" cx="{x:.1f}" cy="{y:.1f}" r="3"/></svg>')
