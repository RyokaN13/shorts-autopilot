"""Числа и даты по-русски — для страницы и командной строки."""
from datetime import date, datetime, timezone

MONTHS = "янв фев мар апр мая июн июл авг сен окт ноя дек".split()
MONTHS_FULL = ("января февраля марта апреля мая июня июля августа сентября октября ноября декабря").split()
MONTHS_NOM = ("январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь").split()
DAYS = "пн вт ср чт пт сб вс".split()
THIN = " "  # узкий неразрывный пробел между разрядами: 62 947


def when(dt: datetime | None) -> str:
    """пт 18 дек 18:00"""
    return f"{DAYS[dt.weekday()]} {dt.day} {MONTHS[dt.month - 1]} {dt:%H:%M}" if dt else "—"


def day(d: date | datetime | None, year: bool = False) -> str:
    """18 дек (2026)"""
    if not d:
        return "—"
    return f"{d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def day_full(d: date | datetime | None) -> str:
    """18 декабря"""
    return f"{d.day} {MONTHS_FULL[d.month - 1]}" if d else "—"


def num(n: int | float | None) -> str:
    """62947 → 62 947"""
    if n is None:
        return "—"
    return f"{round(n):,}".replace(",", THIN)


def _dec(x: float, digits: int) -> str:
    s = f"{x:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{x:.0f}"
    return s.replace(".", ",")


def compact(n: int | float | None) -> str:
    """Для осей и плиток: 950 · 12,3 тыс. · 1,2 млн."""
    if n is None:
        return "—"
    a = abs(n)
    if a < 10_000:
        return num(n)
    if a < 1_000_000:
        return f"{_dec(n / 1000, 1 if a < 100_000 else 0)}{THIN}тыс."
    return f"{_dec(n / 1_000_000, 1)}{THIN}млн"


def pct(x: float | None, digits: int = 1) -> str:
    """0.0345 → 3,5 % (доля); для готовых процентов — pct(v / 100)."""
    if x is None:
        return "—"
    return f"{_dec(x * 100, digits)}{THIN}%"


def duration(sec: int | float | None) -> str:
    """65 → 1:05"""
    if not sec:
        return "—"
    sec = round(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def ago(iso: str | None, now: datetime | None = None) -> str:
    """Сколько прошло: «только что», «12 мин назад», «3 ч назад», «вчера», «5 дн. назад»."""
    if not iso:
        return "никогда"
    then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    now = now or datetime.now(timezone.utc)
    s = (now - then).total_seconds()
    if s < 60:
        return "только что"
    if s < 3600:
        return f"{int(s // 60)}{THIN}мин назад"
    if s < 86400:
        return f"{int(s // 3600)}{THIN}ч назад"
    days = int(s // 86400)
    return "вчера" if days == 1 else f"{days}{THIN}дн. назад"


def plural(n: int, one: str, few: str, many: str) -> str:
    """plural(5, 'ролик', 'ролика', 'роликов') → '5 роликов'"""
    n10, n100 = n % 10, n % 100
    word = one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    return f"{num(n)} {word}"
