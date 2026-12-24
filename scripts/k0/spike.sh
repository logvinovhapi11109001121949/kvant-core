#!/system/bin/sh
# KVANT W-335a: системный зонд. Запускается init'ом как сервис класса core
# (class core стартует на 'on boot' — НЕ зависит от zygote/system_server,
# в отличие от class main, который ждёт trigger_restart_framework).

OUT=/data/local/tmp/kvant_spike.log
# r10: зеркало в /metadata (переживает перезагрузку, без FBE)
META_OUT=/metadata/kvant/logs/spike.log
mkdir -p /metadata/kvant/logs 2>/dev/null || true

{
    echo "KVANT_SPIKE $(date -u +%FT%TZ)"
    echo "uptime_s=$(cut -d' ' -f1 /proc/uptime)"
    echo "selinux_enforce=$(cat /sys/fs/selinux/enforce 2>/dev/null || echo unknown)"
    grep MemAvailable /proc/meminfo 2>/dev/null || true
    grep MemTotal /proc/meminfo 2>/dev/null || true

    echo '--- live native services (HAL)'
    (ps -A -o NAME 2>/dev/null || ps -A) | grep -Ei \
        'cameraserver|camera\.provider|wpa_supplicant|netd|vold|adbd|logd|servicemanager|hwservicemanager|ueventd|surfaceflinger|zygote' || true
    # surfaceflinger/zygote выше должны ОТСУТСТВОВАТЬ — это проверка denylist

    echo '--- devices'
    ls /dev/dri 2>/dev/null || echo 'no /dev/dri'
    ls /dev/kgsl* 2>/dev/null || echo 'no /dev/kgsl'

    echo '--- vulkan ICD files'
    ls /vendor/lib64/hw/vulkan.*.so 2>/dev/null || echo 'no vulkan ICD in /vendor/lib64/hw'

    echo '--- camera provider files'
    ls /vendor/lib64/hw/camera.*.so 2>/dev/null || echo 'no camera HAL in /vendor/lib64/hw'

    echo '--- DE-write test (/data/kvant)'
    if mkdir -p /data/kvant/logs 2>/dev/null \
        && echo "de_write_test=$(date +%s)" > /data/kvant/logs/de_write_test 2>/dev/null; then
        echo 'DE write OK'
    else
        echo 'DE write FAIL'
    fi

    echo '--- interface list (порты/адресация заделов)'
    cat /proc/net/dev 2>/dev/null | tail -n +3 | awk '{print $1}' || true

    echo 'KVANT_SPIKE_END'
} > "$OUT" 2>&1

cp "$OUT" "$META_OUT" 2>/dev/null || true

cat "$OUT"
log -t KVANT_SPIKE "probe finished, log at $OUT"
