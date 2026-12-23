# kvant-core — конвейер KVANT-GSI (W-335)

Сборочный контур дорожки **W-335**: превращение Xiaomi 15 Ultra в headless-сервер KVANT OS
на системном уровне (без Termux, без Android UI).

Мастер-план: `kvant/w335_full_plan.md` v1.1 (утверждён 23.12.2026).

## Куски

| Кусок | Статус | Что делает |
|---|---|---|
| K0 spike | **В работе (W-335a)** | Минимальный DSU-образ: zygote/system_server/surfaceflinger отключены корректной вставкой `disabled` внутрь блока сервиса; нативный зонд `/system/kvant/spike.sh` отвечает на 3 вопроса: грузится ли GSI без system_server, живы ли HAL, DE-запись и RAM |
| K-C image-builder | план | Конвейер инжекта `/system/kvant` + `kvant.rc` в базу, e2fsck, img2simg |
| K-A рантайм | план | llama-server (NDK arm64, GGML_VULKAN=ON, LLAMA_CURL=OFF) + статический runit |
| K-D payload | план | Ядро Квант из Kvant_restore_2212_v3.6: pytest-арбитр, AST-дифф, плейсхолдеры 0.4 |
| K-B камера | план | libkvant_cam.so: persistent-сессия, capabilities, метаданные, fail-closed |
| K-E оболочка | план (W-336) | «Облако Кванта» нативно через DRM/KMS (dumb-buffer → EGL/GBM), без SurfaceFlinger |

## Правила проекта (незыблемы)

- SB-151: внешних каналов нет; WS :8086 — только локальная сеть.
- Fail-closed (AUD-5): ошибка → остановка + журнал, никогда молчаливое продолжение.
- Атомарность: .tmp + fsync + rename.
- Правило 0.4: секреты — только плейсхолдеры CHANGE_ON_PHONE_W335; в образе и CI их нет физически.
- Правило 0.7: install_304.sh / tools/install_305.sh не трогать.
- Тест-арбитр: порты 11435/11436/11437/8086, API_SPEC.md без изменений.

## Базовый GSI

Передаётся временной ссылкой с Яндекс Диска через dispatch input; обязательная сверка md5;
истёкшая/битая ссылка → workflow падает (fail-closed), не качает мусор. Готовый образ — в Actions Artifacts.
