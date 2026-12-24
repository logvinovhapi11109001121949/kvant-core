# W-342/r18: синхронизация web_ui Сборки №304 с KvantLauncher

## Контекст

KvantLauncher (HOME, /system/app) и web_ui.py (Сборка №304, порт 8086,
env `KVANT_WEB_PORT`, скан 8086–8095) рассинхронизированы:

1. **Нет маршрутов** `GET /api/brief` (карточка сводки) и
   `POST /api/command` (omni-bar) — Launcher получает 404, карточка
   остаётся «web_ui недоступен (view-only)».
2. **Аутентификация**: web_ui ждёт `Authorization: Bearer <token>` (W-295/E),
   а Launcher шлёт `X-KVANT-Token: <token>` и подключается к
   `ws://127.0.0.1:8086/ws?token=<token>` (query). При настроенном токене
   WS отклоняется 401 (fail-closed), REST — тоже 401.

## Патч

`w342_webui_304_fix.patch` — unified diff против
`deployment/agent/web_ui.py` из дампа Сборки №304 (31 722 Б). Патч нормализован
в LF — если на диске CRLF, применяйте `patch -l --force` или руками.

Изменения:

- `_request_token_matches()` — принимает и Bearer, и `X-KVANT-Token`
  (один токен, два формата доставки; только `hmac.compare_digest`).
- `_auth_ok()` — переключён на новый хелпер.
- `_handle_ws()` — дополнительный приём `?token=` из query (loopback-only,
  токены не логируются). Bearer/X-KVANT-Token по-прежнему работают.
- Маршруты `GET /api/brief` и `POST /api/command` + обработчики.

## Контракты

- `GET /api/brief` → `200 text/plain` — свежий брифинг
  `brain.morning_brief.build_brief(rish_ok)` (тот же расчёт, что у службы
  kvant-brief); `503 text/plain "brief недоступен"` — если модуль мозга
  недоступен (Launcher тогда показывает «web_ui недоступен (view-only)»).
- `POST /api/command` body `{"cmd": "..."}` (также принимает `command`/
  `text`) → `{"ok": true, "result": ...}` через существующий
  `on_quick_command` (тот же путь, что WS-событие `quick`); ошибки 400/503/500.
- Заголовок auth: `X-KVANT-Token: <token>` ИЛИ `Authorization: Bearer <token>`.
  WS дополнительно: `?token=<token>` в query.

## Проверки

- `python -m py_compile deployment/agent/web_ui.py`
- Без настроенного токена: `curl -s 127.0.0.1:8086/api/brief` — не 401/404.
- С токеном: `curl -s -H "X-KVANT-Token: $T" 127.0.0.1:8086/api/brief` — 200;
  `curl -s -H "X-KVANT-Token: $T" -H "Content-Type: application/json" \
    -d '{"cmd":"статус"}' 127.0.0.1:8086/api/command`.
- `wscat`/браузер: `ws://127.0.0.1:8086/ws?token=$T` — коннект без 401.

Правило 0.4: в патче нет секретов; токен по-прежнему только в
`/data/kvant/config/bridge.token`.
