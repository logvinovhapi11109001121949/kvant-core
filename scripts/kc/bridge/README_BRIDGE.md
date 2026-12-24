# KvantBridge (W-340) — привилегированный системный мост (каркас)

## Что это
Приложение `com.kvant.bridge` в `/system/priv-app/KvantBridge/KvantBridge.apk`,
слушающее `127.0.0.1:11440` и выполняющее привилегированные операции для
Python-мозга Кванта (main.py в chroot, порт 8080):

- чтение UI-дерева активного окна (через AccessibilityService);
- эмуляция ввода (тап/свайп через `InputManager.injectInputEvent`, INJECT_EVENTS);
- скриншоты (`/system/bin/screencap`, READ_FRAME_BUFFER);
- управление настройками Secure/Global (WRITE_SECURE_SETTINGS);
- действия во всех user-профилях (INTERACT_ACROSS_USERS);
- перехват системного звука (CAPTURE_AUDIO_OUTPUT + AudioRecord).

## Почему порт 11440, а не 11436
11435/11436/11437 заняты Квантом (llama-server / embedder / reranker —
правило проекта: порты арбитра не менять). Мост слушает 11440.

## Уровень привилегий
Разрешения выдаются через `/system/etc/permissions/privapp-permissions-kvant.xml`
(allowlist priv-app в /system/priv-app) — platform-подпись НЕ требуется для
signature|privileged-разрешений priv-app на system-разделе.

### Вариант с UID=1000 (system)
`android:sharedUserId="android.uid.system"` в манифесте даёт uid 1000, но требует
подписи ключом платформы (у владельца их нет, GSI подписан release-keys сборщика).
Пока НЕ включено в манифест: каркас работает как priv-app с выдачей разрешений
через allowlist. Включить sharedUserId можно позже, при появлении ключа платформы.

## Сборка APK (следующий шаг, W-341)
1. android-sdk (cmdline-tools), `aapt2` + `d8` + `apksigner` (или Gradle).
2. `aapt2 link` с manifest; компиляция Java (javac --release 11);
   `d8 --release` в classes.dex; упаковка `zipalign`+`apksigner` с debug-ключом.
3. Вшивание в образ: шаг в workflow копирует APK в
   `/system/priv-app/KvantBridge/KvantBridge.apk` (0644, root:root) и
   `privapp-permissions-kvant.xml` в `/system/etc/permissions/` (0644, root:root).
   До готовности APK вшивание НЕ выполняется (fail-closed).

## Токен
Все операции кроме health требуют токен из `/data/kvant/config/bridge.token`.
Секретов в коде нет (правило 0.4): токен создаётся владельцем на устройстве.
