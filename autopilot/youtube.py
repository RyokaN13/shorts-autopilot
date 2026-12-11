"""YouTube: вход через Google OAuth, загрузка с отложенной публикацией, ролики и статистика канала.

YouTube Data API v3      — загрузка, список роликов, просмотры, лайки, комментарии;
YouTube Analytics API v2 — просмотры по дням, досмотр, время просмотра (необязательно).
"""
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from .config import Config
from .library import Video

UPLOAD = "https://www.googleapis.com/auth/youtube.upload"           # загрузка роликов
READONLY = "https://www.googleapis.com/auth/youtube.readonly"       # ролики и статистика канала
ANALYTICS = "https://www.googleapis.com/auth/yt-analytics.readonly"  # досмотр и просмотры по дням

SCOPES = [UPLOAD, READONLY]          # без них сервис не работает
LOGIN_SCOPES = SCOPES + [ANALYTICS]  # при входе просим и аналитику; без неё всё, кроме досмотра, работает


class LoginNeeded(RuntimeError):
    pass


class AnalyticsUnavailable(RuntimeError):
    def __init__(self, status: str, note: str):
        super().__init__(note)
        self.status = status  # disabled | error


def build_body(video: Video, publish_at: datetime, cfg: Config) -> dict:
    """Тело запроса videos.insert.

    privacyStatus всегда private + publishAt: ролик выйдет сам в свой слот.
    Без явного статуса YouTube сразу сделал бы ролик публичным.
    """
    snippet = {
        "title": video.title,
        "description": video.description,
        "categoryId": cfg.category_id,
    }
    tags = video.tags or cfg.default_tags
    if tags:
        snippet["tags"] = tags
    return {
        "snippet": snippet,
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "selfDeclaredMadeForKids": cfg.made_for_kids,
        },
    }


def login_info(secrets_dir: Path) -> dict:
    """Что известно о входе без обращения к Google: есть ли ключ и токен, какие права выданы."""
    token = secrets_dir / "token.json"
    info = {"client": (secrets_dir / "client_secret.json").exists(), "token": token.exists(),
            "scopes": [], "login_at": None}
    if token.exists():
        info["scopes"] = json.loads(token.read_text(encoding="utf-8")).get("scopes", [])
    stamp = secrets_dir / "login_at.txt"
    if stamp.exists():
        info["login_at"] = stamp.read_text(encoding="utf-8").strip()
    return info


def credentials(secrets_dir: Path, interactive: bool = True, open_browser: bool = True, force: bool = False):
    """token.json, если он ещё жив; иначе вход в браузере по client_secret.json.

    open_browser=False — напечатать ссылку, чтобы открыть её в нужном браузере.
    force=True — войти заново, даже если токен жив (например, чтобы выдать право на аналитику).
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token = secrets_dir / "token.json"
    client = secrets_dir / "client_secret.json"
    # Без второго аргумента: иначе google-auth подставит SCOPES вместо прав, реально выданных при входе.
    creds = Credentials.from_authorized_user_file(str(token)) if token.exists() and not force else None
    if creds and not creds.has_scopes(SCOPES):
        creds = None  # прав в SCOPES больше, чем в сохранённом входе, — нужен новый вход
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            token.write_text(creds.to_json(), encoding="utf-8")
            return creds
        except RefreshError:
            # У приложения в тестовом режиме Google вход живёт 7 дней — нужен новый.
            creds = None
    if not client.exists():
        raise LoginNeeded(f"Нет {client.name} в папке secrets — см. раздел README «Настройка Google».")
    if not interactive:
        raise LoginNeeded("Нужен вход в Google: python -m autopilot login --no-browser")
    flow = InstalledAppFlow.from_client_secrets_file(str(client), LOGIN_SCOPES)
    creds = flow.run_local_server(
        port=0, open_browser=open_browser,
        authorization_prompt_message="Откройте ссылку в браузере, где вы вошли в аккаунт канала:\n{url}",
        success_message="Вход выполнен. Окно можно закрыть.",
    )
    if not creds.has_scopes(SCOPES):
        raise LoginNeeded("При входе не выданы права на загрузку и просмотр канала — войдите заново и отметьте их.")
    secrets_dir.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    (secrets_dir / "login_at.txt").write_text(datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                             encoding="utf-8")
    return creds


def has_analytics(creds) -> bool:
    return creds.has_scopes([ANALYTICS])


def _client(creds):
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(creds, video: Video, body: dict) -> str:
    """Загружает файл, возвращает id ролика."""
    from googleapiclient.http import MediaFileUpload

    media = MediaFileUpload(str(video.file), mimetype="video/mp4", chunksize=-1, resumable=True)
    request = _client(creds).videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    return response["id"]


def iso_duration(value: str) -> int:
    """PT1M5S → 65 секунд."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def channel_videos(creds) -> tuple[dict, list[dict]]:
    """Канал (название, подписчики, просмотры) и все его ролики со статистикой,
    включая приватные и запланированные. Около 1 единицы квоты на 50 роликов."""
    youtube = _client(creds)
    found = youtube.channels().list(part="snippet,contentDetails,statistics", mine=True).execute().get("items", [])
    if not found:
        return {}, []
    ch = found[0]
    st = ch.get("statistics", {})
    info = {
        "id": ch["id"],
        "title": ch["snippet"]["title"],
        "subscribers": int(st.get("subscriberCount", 0)),
        "views": int(st.get("viewCount", 0)),
        "videos": int(st.get("videoCount", 0)),
    }
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, page = [], None
    while True:
        resp = youtube.playlistItems().list(part="contentDetails", playlistId=uploads,
                                            maxResults=50, pageToken=page).execute()
        ids += [i["contentDetails"]["videoId"] for i in resp.get("items", [])]
        page = resp.get("nextPageToken")
        if not page:
            break
    videos = []
    for k in range(0, len(ids), 50):
        resp = youtube.videos().list(part="snippet,status,statistics,contentDetails",
                                     id=",".join(ids[k:k + 50])).execute()
        for v in resp.get("items", []):
            vs = v.get("statistics", {})
            videos.append({
                "id": v["id"],
                "title": v["snippet"]["title"],
                "privacy": v["status"]["privacyStatus"],
                # запланированный ролик — publishAt, вышедший — publishedAt
                "when": v["status"].get("publishAt") or v["snippet"].get("publishedAt"),
                "views": int(vs.get("viewCount", 0)),
                "likes": int(vs.get("likeCount", 0)),
                "comments": int(vs.get("commentCount", 0)),
                "duration": iso_duration(v.get("contentDetails", {}).get("duration", "")),
            })
    return info, videos


def _rows(resp: dict) -> list[dict]:
    names = [h["name"] for h in resp.get("columnHeaders", [])]
    return [dict(zip(names, r)) for r in resp.get("rows", []) or []]


def analytics(creds, start: date, end: date) -> tuple[list[dict], dict[str, dict]]:
    """Просмотры канала по дням и досмотр каждого ролика за период. Нужна включённая
    YouTube Analytics API в проекте Google Cloud и право yt-analytics.readonly."""
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    period = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat()}
    try:
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        daily = _rows(ya.reports().query(
            **period, metrics="views,estimatedMinutesWatched,subscribersGained,subscribersLost",
            dimensions="day", sort="day").execute())
        per_video = _rows(ya.reports().query(
            **period, metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
            dimensions="video", sort="-views", maxResults=200).execute())
    except HttpError as exc:
        text = str(exc)
        if exc.resp.status == 403 and any(s in text for s in (
                "accessNotConfigured", "has not been used", "SERVICE_DISABLED", "is disabled")):
            raise AnalyticsUnavailable("disabled", "YouTube Analytics API не включена в проекте Google Cloud.")
        raise AnalyticsUnavailable("error", f"YouTube Analytics API ответила {exc.resp.status}: {exc.reason}")
    days = [{"date": r["day"], "views": int(r["views"]), "minutes": float(r["estimatedMinutesWatched"]),
             "subs": int(r["subscribersGained"]) - int(r["subscribersLost"])} for r in daily]
    videos = {r["video"]: {"avg_view_pct": float(r["averageViewPercentage"]),
                           "avg_view_sec": float(r["averageViewDuration"]),
                           "minutes": float(r["estimatedMinutesWatched"])} for r in per_video}
    return days, videos
