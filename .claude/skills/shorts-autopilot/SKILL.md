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
`topic.txt`) → `library.scan` → `checks.check_all` → `planner.build_queue` (слоты из `config.yaml`,
одна тема не подряд) → `youtube.upload` (private + publishAt) → `state.json`. `core.sync` сверяет
библиотеку с каналом по названию и отмечает выложенные в `state.json` (`source: channel`).

| Файл | За что отвечает |
|---|---|
| `autopilot/config.py` | Настройки: `--config` → `AUTOPILOT_CONFIG` → `config.yaml` → `config.example.yaml` (демо) |
| `autopilot/library.py` | Сканирование папки с роликами |
| `autopilot/checks.py` | Правила YouTube: 100 символов в названии, 5000 байт в описании, `<` `>`, 15 хештегов, Shorts до 3 минут и не горизонтальные |
| `autopilot/planner.py` | Слоты расписания, `MIN_LEAD` = 1 час, чередование тем |
| `autopilot/youtube.py` | Вход Google OAuth (`secrets/`), права upload + readonly, тело запроса, загрузка, список роликов канала |
| `autopilot/core.py` | Общий сценарий: snapshot, dry_run, upload_next, sync (сверка с каналом) |
| `autopilot/__main__.py` | Командная строка |
| `app.py`, `templates/`, `static/` | Страница на Flask, 127.0.0.1:5000 (`AUTOPILOT_PORT` меняет порт) |
| `demo/make_demo.py` | Демо-библиотека: 7 роликов, два с ошибками (нужен ffmpeg) |
| `tests/` | pytest без сети |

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
2. Новое правило проверки — в `checks.py`, с тестом в `tests/test_autopilot.py`.
3. После правки: `.venv/Scripts/python -m pytest -q`, затем `python -m autopilot check` и
   `python -m autopilot plan` на демо (`AUTOPILOT_CONFIG=config.example.yaml`).
4. Поменялось поведение или интерфейс — обнови README и скрины в `images/`.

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

## Подготовить к публикации на GitHub

1. `git status` — в коммит не должны попасть `secrets/`, `config.yaml`, `state.json`, `videos/`,
   `*.mp4`, `.venv/` (всё это в `.gitignore`).
2. `git diff --cached` и поиск по индексу: нет `client_secret`, `refresh_token`, `"token"`,
   личных путей и адресов почты.
3. Тесты зелёные, README и скрины соответствуют текущему интерфейсу.
4. Почта автора коммитов — адрес `…@users.noreply.github.com`, а не личная или рабочая.

## Нельзя без явного "да" пользователя

- Настоящая загрузка: кнопка "Загрузить" или `upload --yes`. Сначала — сверка с каналом, пробный прогон и вопрос.
- Коммит и push. Создание репозитория на GitHub.
- Удаление роликов на YouTube и правка `state.json` руками.
