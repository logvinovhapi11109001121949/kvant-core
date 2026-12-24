# W-340: глубокое системное внедрение (r12) — чек-лист

## Статус: патч КАРКАС+БАГФИКС применён в коде (r12), сборка НЕ запущена

## Что внедрено в r12 (вшитый слой)
1. kvant-boot-sys.sh (вшитый K-C):
   - монтирование псевдо-ФС в chroot (proc/sysfs/dev/dev/pts/dev/shm) идемпотентно;
   - PID-синхронизация с kquant-keeper: устаревшие llama-server.pid/kvant-brain.pid
     стираются после прохода лока; brain PID — из $! (exec в sh -c);
     llama PID — по inode слушающего сокета (port_pid) + атомарная запись;
   - lock-гейт и wait-таймеры — по монотонному времени ядра (/proc/uptime);
   - при /system/kvant/FULL_OS.flag — ожидание sys.boot_completed=1 (≤60 с,
     fail-closed: если не выставился — стек не поднимаем);
   - LD_LIBRARY_PATH дополнен /vendor/lib64, /vendor/lib64/hw, /odm/lib64.
2. kvant_voice.rc + voice_boot.sh: каркас голосового контура (Vosk STT +
   Piper TTS, параметры из soul/kvant.prop, класс late_start, seclabel kvant_t,
   группа audio, прямой доступ к /dev/snd). Исполнитель контура пока ищется в
   payload (deployment/termux/voice/run) — если нет, слой только логирует.
3. plat_sepolicy.cil (r12-блок, append):
   kvant_t + permissive (как r10) +
   allow kvant_t на gpu_device, dmabuf_heap_device, dmabuf_system_heap_device,
   dmabuf_system_secure_heap_device, graphics_device, video_device, audio_device,
   vendor_file (только типы, подтверждённые в базовой cil — проверено grep'ом).
   Vendor-типы (fastrpc-cdsp/adsp, kgsl-специфичные) в plat cil НЕ добавлены —
   их нет в базовой платформе, добавление сломает компиляцию политики.
4. KvantBridge (каркас, НЕ вшивается в r12): AndroidManifest, сервис-мост
   127.0.0.1:11440, Accessibility-сервис, privapp-permissions-kvant.xml.

## Смещения портов
- мост 11440 (запрошенные 11436 заняты embedder, 11437 — reranker;
  правило: порты арбитра не менять).

## Незакрытые шаги (W-341 и далее)
- сборка APK KvantBridge (см. bridge/README_BRIDGE.md) и шаг вшивания в workflow;
- платформенная подпись (для UID=1000) — при наличии ключа владельца;
- исполнитель голосового контура в payload (deployment/termux/voice/run);
- перевод kvant_t в enforcing (W-337, отдельно);
- прошивка r12 — только после явного подтверждения владельца.

## Безопасность (не менялось)
- офлайн-диагностика и зеркалирование логов в /metadata/kvant/logs;
- права 0755/0644, root:root; секретов в коде и образе нет;
- Tor hidden service и локальный AES-сейф — без изменений (hardening on-device).
