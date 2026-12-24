# W-342 Kvant Visual Shell — Obsidian & Amber (Taku OS concept)

Фирменная визуальная оболочка KVANT OS для r14: агентский хаб вместо сетки иконок.
Палитра: чёрный `#000000` (AMOLED), панели `#0D0D0D`, акцент `#FFB000`.

## Архитектура

```
[phone boot] ──> kvant_boot.rc ──> kvant-boot.sh (v4.2, fail-closed GPU-гейт)
                                    │
                 /system/kvant/soul ┘ (порты: 8080 brain, 11435 llama,
                                       11436 embedder, 11437 reranker,
                                       11440 мост, 8086 web_ui)

KvantLauncher (HOME, /system/app) ─┐
  WebView fullscreen (HW accel)    │  HTTP  + WebSocket
  assets/index.html                ├──────> 127.0.0.1:8086 (web_ui.py)
  sphere/feed/telemetry/omni-bar   │        X-KVANT-Token: bridge.token
  app drawer (JS bridge)           │
KvantOverlay (SYSTEM_ALERT_WINDOW) ┤  GET/POST 127.0.0.1:11440 (мост)
  floating bubble + СТОП           │        X-KVANT-Token: bridge.token
KvantThemeOverlay (RRO)            ┘
  /product/overlay — перекрывает Material You палитру платформы
```

**Безопасность (жёсткие правила):**
- весь трафик shell↔backend — только `127.0.0.1`, наружу не выходит;
- авторизация — `X-KVANT-Token` из `/data/kvant/config/bridge.token`, читается на устройстве;
  без токена UI переходит в view-only (exec-операции недоступны) — fail-closed;
- в репозитории нет ни ключей, ни токенов (правило 0.4); debug-keystore генерируется
  в CI-воркспейсе и не коммитится;
- WebView: `allowFileAccess=false`, `allowContentAccess=false`, загрузка только
  `file:///android_asset/` и `http://127.0.0.1` — иначе блокируется.

## Структура в репо kvant-core

```
scripts/kc/
  bootanim_v2/gen_bootanimation_v2.py   # генератор 1440x3200@60fps, ZIP_STORED
  kvantlauncher/                        # системный HOME (WebView-контейнер)
    AndroidManifest.xml                 #   category.HOME, hardwareAccelerated
    src/com/kvant/launcher/MainActivity.java
    assets/index.html                   #   сфера / лента / телеметрия / omni-bar / drawer
  kvantoverlay/
    AndroidManifest.xml                 #   SYSTEM_ALERT_WINDOW, foreground service
    src/com/kvant/overlay/KvantOverlayService.java
    src/com/kvant/overlay/OverlayControlActivity.java
  kvant_theme_rro/
    AndroidManifest.xml                 #   overlay targetPackage=android
    res/values/colors.xml               #   system_accent1_*/neutral* → #000000/#0D0D0D/#FFB000
  build_visual_shell.sh                 # aapt2/javac/d8/apksigner (ephemeral keystore)
  inject_kvant_layer.py                 # r14: генерация bootanim + вшивание APK (fail-closed)
dist/                                   # артефакты APK (не коммитятся)
```

## Bootanimation v2

- `desc.txt`: `1440 3200 60` + `p 1 0 part0` (play once) + `p 0 0 part1` (loop);
- part0 (1.5 c = 90 кадров): проявление гекс-логотипа KVANT на чистом чёрном,
  экспоненциально затухающий jitter («стабилизация»), три индикатора инициализации
  (INIT KERNEL / MOUNT KVANT / LOAD MODEL), финал — сжатие в кольцо;
- part1 (3 c = 180 кадров): «дыхание» янтарного кольца, период пульсации равен длине
  части → последний кадр == первый, склеек нет;
- хранение: **ZIP_STORED** (проверка в генераторе: любой DEFLATED-элемент → exit 1);
- воспроизводимость: без случайных сидов, без сети; smoke-прогон: `--scale 0.1`;
- генерация в CI: вызывает `inject_kvant_layer.py` (pip install pillow при отсутствии),
  менять `.github/workflows/k0_spike.yml` не требуется.

## Интеграция в сборку r14

1. `inject_kvant_layer.py` (после вшивания слоя):
   - генерирует `bootanimation.zip` и вшивает в `/system/media/` (как r9);
   - если `dist/KvantLauncher.apk` / `KvantOverlay.apk` / `KvantThemeOverlay.apk`
     существуют — вшивает их (`/system/app/...`, `/system/product/overlay/...`);
     если нет — WARN и продолжение (fail-closed, APK не обязателен для сборки r14).
2. Сборка APK: `ANDROID_JAR=/path/android.jar ./build_visual_shell.sh` —
   локально или на runner'е с SDK; результат — `scripts/kc/visual_shell_dist/`
   рядом с модулем (не в git).
3. На устройстве (root, после загрузки r14):
   - HOME: при первом выборе launcher'а выбрать KVANT (либо удалить Launcher3
     из образа — отдельное решение владельца);
   - Overlay: `su -c "appops set com.kvant.overlay SYSTEM_ALERT_WINDOW allow"`
     + `am start-foreground-service -n com.kvant.overlay/.OverlayControlActivity`;
   - RRO: `su -c "cmd overlay enable com.kvant.theme.overlay"`.
4. Приватные permissions (`privapp-permissions-kvant.xml`) расширять не нужно:
   HOME не требует privileged-уровня; SYSTEM_ALERT_WINDOW выдаётся appops'ом от root.

## Известные риски / верификация на r14

- RRO: не все framework-цвета overlayable — несовпадения молча игнорируются
  (проверять `cmd overlay list` и скриншоты шторки на устройстве);
- blur: `RENDER_EFFECT`/`backdrop-filter` требуют GPU-ускорения WebView — на 8 Elite
  включено; на слабых графиках выпадет на полупрозрачный фон (не ломается);
- голосовой активатор omni-bar пока триггерит захват через web_ui-канал (Vosk/Piper
  остаются на бэкенде, W-337 гейт `VOICE_ENABLED` — решение владельца);
- статусные поля сферы читают поллингом `/status` моста (11440); полей WebSocket
  `voice_level/thinking/llm/tor/bridge` нужно проверить на реальном web_ui (r14).
