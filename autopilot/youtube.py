"""YouTube Data API v3: вход через Google OAuth и загрузка с отложенной публикацией."""
from datetime import datetime, timezone
from pathlib import Path

from .config import Config
from .library import Video

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",    # загрузка роликов
    "https://www.googleapis.com/auth/youtube.readonly",  # сверка с тем, что уже есть на канале
]


class LoginNeeded(RuntimeError):
    pass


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


def credentials(secrets_dir: Path, interactive: bool = True, open_browser: bool = True):
    """token.json, если он ещё жив; иначе вход в браузере по client_secret.json.

    open_browser=False — напечатать ссылку, чтобы открыть её в нужном браузере.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token = secrets_dir / "token.json"
    client = secrets_dir / "client_secret.json"
    # Без второго аргумента: иначе google-auth подставит SCOPES вместо прав, реально выданных при входе.
    creds = Credentials.from_authorized_user_file(str(token)) if token.exists() else None
    if creds and not creds.has_scopes(SCOPES):
        creds = None  # прав в SCOPES стало больше, чем в сохранённом входе, — нужен новый вход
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
        raise LoginNeeded(f"Нет {client.name} в {secrets_dir} — см. раздел README «Настройка Google».")
    if not interactive:
        raise LoginNeeded("Нужен вход в Google: python -m autopilot login")
    flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
    creds = flow.run_local_server(
        port=0, open_browser=open_browser,
        authorization_prompt_message="Откройте ссылку в браузере, где вы вошли в аккаунт канала:\n{url}",
        success_message="Вход выполнен. Окно можно закрыть.",
    )
    secrets_dir.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    return creds


def upload(creds, video: Video, body: dict) -> str:
    """Загружает файл, возвращает id ролика."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    media = MediaFileUpload(str(video.file), mimetype="video/mp4", chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    return response["id"]


def channel_videos(creds) -> tuple[str, list[dict]]:
    """Название канала и все его ролики, включая приватные и запланированные."""
    from googleapiclient.discovery import build

    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    found = youtube.channels().list(part="snippet,contentDetails", mine=True).execute().get("items", [])
    if not found:
        return "", []
    uploads = found[0]["contentDetails"]["relatedPlaylists"]["uploads"]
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
        resp = youtube.videos().list(part="snippet,status", id=",".join(ids[k:k + 50])).execute()
        for v in resp.get("items", []):
            videos.append({
                "id": v["id"],
                "title": v["snippet"]["title"],
                "privacy": v["status"]["privacyStatus"],
                # запланированный ролик — publishAt, вышедший — publishedAt
                "when": v["status"].get("publishAt") or v["snippet"].get("publishedAt"),
            })
    return found[0]["snippet"]["title"], videos
