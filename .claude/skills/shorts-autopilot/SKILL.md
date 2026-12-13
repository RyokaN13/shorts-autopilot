---
name: shorts-autopilot
description: Работа с репозиторием Shorts Autopilot (автопубликация коротких видео на YouTube по расписанию) — развернуть у себя, запустить страницу и демо, настроить свой канал и Google, внести изменения, проверить ошибки, обновить README, подготовить к публикации на GitHub. Вызывать, когда пользователь работает с этим проектом.
argument-hint: "[развернуть | запустить | изменить <что> | проверить | опубликовать]"
allowed-tools: Read, Grep, Glob, Edit, Write, Bash(python *), Bash(.venv/*), Bash(git status*), Bash(git diff*)
---

# Shorts Autopilot

Задача пользователя: `$ARGUMENTS` (пусто — спроси, что нужно: развернуть, запустить, изменить,
проверить или опубликовать).

## Как устроен проект

Папка с роликами (одна подпапка — один ролик: `video.mp4`, `title.txt`, `description.txt`,
`topic.txt`) → `library.scan` → `media.probe_all` (ffprobe с кэшем) → `checks.check_all` →
`planner.build_queue` (свободные слоты из `config.yaml`, одна тема не подряд) → `youtube.upload`
(private + publishAt) → `state.json` + журнал. `core.sync` сверяет библиотеку с каналом по названию,
отмечает выложенные (`source: channel`) и пишет статистику и аналитику в `stats.json`.
`core.autopilot` = sync + загрузка роликов со слотами в ближайшие `days_ahead` дней.
Страница не ходит в YouTube: `dashboard.py` собирает всё из библиотеки, `state.json` и `stats.json`.

| Файл | За что отвечает |
|---|---|
| `autopilot/config.py` | Настройки: `--config` → `AUTOPILOT_CONFIG` → `config.yaml` → `config.example.yaml` (демо) |
| `autopilot/library.py` | Сканирование папки с роликами |
| `autopilot/checks.py` | Правила YouTube: 100 символов в названии, 5000 байт в описании, `<` `>`, 15 хештегов, Shorts до 3 минут и не горизонтальные |
| `autopilot/media.py` | Кэш ffprobe (`.cache/probe.json`, параллельно), превью кадра `.cache/thumbs/<key>.jpg` |
| `autopilot/planner.py` | Слоты расписания, `MIN_LEAD` = 1 час, занятые дни, чередование тем |
| `autopilot/state.py`, `stats.py` | `state.json` (загружено, исключено, meta, events) и `stats.json` (канал, ролики, история по дням, аналитика) |
| `autopilot/youtube.py` | Вход Google OAuth (`secrets/`), права upload + readonly (+ yt-analytics.readonly), загрузка, ролики канала, аналитика |
| `autopilot/core.py` | Общий сценарий: snapshot, dry_run, upload_items/next/one, due, autopilot, sync, skip; `DemoMode` при `demo: true` |
| `autopilot/dashboard.py`, `charts.py`, `fmt.py` | Статусы строк, показатели, календарь, «требует внимания»; графики SVG; числа и даты по-русски |
| `autopilot/__main__.py` | Командная строка |
| `app.py`, `templates/`, `static/` | Страница на Flask, 127.0.0.1:5000 (`AUTOPILOT_PORT` меняет порт); шаблоны перечитываются только после перезапуска |
| `demo/make_demo.py` | Демо-канал: 120 роликов, `demo/state.json`, `demo/stats.json` с выдуманной статистикой (нужен ffmpeg) |
| `tests/` | pytest без сети, включая смоук всех страниц |

## Развернуть у себя

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Linux/macOS: .venv/bin/python
.venv/Scripts/python demo/make_demo.py
.venv/Scripts/python -m pytest -q
.venv/Scripts/python app.py
```

Нужны Python 3.10+ и ffmpeg в PATH (для демо и проверки видео; без ffprobe проверка видео
пропускается). Свой канал: скопировать `config.example.yaml` в `config.yaml`, поменять `library`,
`slots`, `channel`, `category_id`. Доступ к YouTube — по разделу README "Настройка Google";
`client_secret.json` пользователь скачивает сам и кладёт в `secrets/`.

## Внести изменение

1. Найди модуль по таблице выше. Логику держи в `autopilot/`, а `app.py` и `__main__.py` оставь
   тонкими: оба вызывают `core`.
2. Новое правило проверки — в `checks.py`, с тестом в `tests/test_autopilot.py`. Новый показатель или
   статус — в `dashboard.py`; новый график — в `charts.py` (один цвет серии `--series`, подписи цветом
   текста, подсказки через `data-tip`).
3. После правки: `.venv/Scripts/python -m pytest -q`, затем `python -m autopilot check` и
   `python -m autopilot plan` на демо (`AUTOPILOT_CONFIG=config.example.yaml`).
4. Поменялось поведение или интерфейс — обнови README и скрины в `images/`. Скрины — только с демо
   (`AUTOPILOT_CONFIG=config.example.yaml`), без цифр настоящего канала: headless Chrome
   `--screenshot --window-size=1440,1300 --no-proxy-server` по адресу запущенной страницы.

## Проверить ошибки

- Страница не открывается — смотри вывод `python app.py`. Запросы к 127.0.0.1 через системный
  прокси могут вернуть чужую ошибку: проверяй браузером или `curl --noproxy '*'`.
- `LoginNeeded` — нет `secrets/client_secret.json` или истёк вход (в режиме Testing вход живёт
  7 дней): `python -m autopilot login`.
- `insufficientPermissions` — в `token.json` старый набор прав: `credentials()` сам просит новый
  вход, если в `SCOPES` прав больше, чем в токене; вручную — `python -m autopilot login`.
- Сверка нашла меньше, чем есть на канале — сравни названия: `core.norm_title` убирает хештеги,
  кавычки, регистр и лишние пробелы, остальное должно совпадать.
- `quotaExceeded` — дневная квота загрузок (100 в день на проект), продолжить завтра.
- Ролик "не пройдёт" — замечания в карточке; это ошибки `checks.py`, а не YouTube.
- Нет досмотра и графика по дням — `stats.analytics.status`: `no_scope` (войти заново с правом аналитики),
  `disabled` (включить YouTube Analytics API в Google Cloud), `error` (текст в `note`).
- Автопилот ничего не загрузил — журнал на странице «Настройки» и `autopilot.log`: при ошибке обновления
  он намеренно останавливается до загрузки.

## Подготовить к публикации на GitHub

1. `git status` — в коммит не должны попасть `secrets/`, `config.yaml`, `state.json`, `videos/`,
   `*.mp4`, `.venv/` (всё это в `.gitignore`).
2. `git diff --cached` и поиск по индексу: нет `client_secret`, `refresh_token`, `"token"`,
   личных путей и адресов почты.
3. Тесты зелёные, README и скрины соответствуют текущему интерфейсу.
4. Почта автора коммитов — адрес `…@users.noreply.github.com`, а не личная или рабочая.

## Нельзя без явного "да" пользователя

- Настоящая загрузка: кнопки "Загрузить", "Загрузить в слот", "Запустить автопилот", `upload --yes`,
  `run --yes`. Сначала — обновление с YouTube, пробный прогон и вопрос.
- Создание задачи в Планировщике задач — команду показать, создаёт пользователь.
- Коммит и push. Создание репозитория на GitHub.
- Удаление роликов на YouTube и правка `state.json` руками.
