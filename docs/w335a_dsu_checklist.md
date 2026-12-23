# W-335a · Чек-лист DSU-приёмки (Xiaomi 15 Ultra)

Готовый артефакт: `kvant-gsi-w335-spike` из прогона workflow **K0 DSU-spike** в репо `kvant-core`.
Внутри: `KVANT-GSI-W335-spike.img` (sparse), `KVANT-GSI-W335-spike.gz` (для DSU-загрузчика), sha256-файлы.

## Шаг 1. Доставить .gz на телефон

Вариант А (как в репетиции DSU 22.12 — твой отработанный путь): загрузить `.gz` на Диск → временная ссылка.
Вариант Б: локальный HTTP с ПК: `python3 -m http.server 8000` в папке с `.gz`, URL `http://<IP-ПК>:8000/...`.

## Шаг 2. Загрузить через DSU

1. Настройки → Для разработчиков → DSU Loader (путь как в репетиции).
2. Вставить URL на `.gz`, дождаться установки (экран может гаснуть — это норма).
3. Перезагрузка в DSU-контур.

## Шаг 3. Проверки по ADB

```sh
adb devices                      # телефон в DSU должен быть виден
adb shell cat /data/local/tmp/kvant_spike.log
adb logcat -d | grep KVANT_SPIKE
adb shell cat /proc/meminfo | grep -E 'MemTotal|MemAvailable'
adb shell ps -A | grep -E 'cameraserver|camera.provider|wpa_supplicant|adbd|logd'
adb shell ps -A | grep -E 'zygote|surfaceflinger'   # ожидаем ПУСТО
```

## Шаг 4. Ответить на три вопроса spike

1. **Загрузка без system_server:** телефон поднялся? ADB жив? Если чёрный экран — это НОРМА, важен ADB.
2. **HAL живы:** в логе зонда присутствуют cameraserver/camera.provider, wpa_supplicant, vold, logd; файлы vulkan.*.so найдены. Wi-Fi проверяем по факту: `adb shell cmd wifi start-scan` или индикатор.
3. **DE-запись и RAM:** в логе `DE write OK`; зафиксировать MemAvailable/MemTotal — это база для RAM-бюджета W-335c.

## Шаг 5. Откат

Перезагрузка → телефон должен вернуться в основную прошивку. Проверить, что DSU-контур снят (Настройки → DSU), либо дождаться автоудаления.

## Что фиксировать в отчёт

- Успех/неуспех каждого из 3 вопросов.
- MemAvailable сразу после загрузки (ГБ).
- Любые строки в `dmesg`/`logcat` с `avc: denied` по нашим сервисам (для плана SELinux).
- Список живых HAL из `ps -A` — станет входом в белый список W-335b.
