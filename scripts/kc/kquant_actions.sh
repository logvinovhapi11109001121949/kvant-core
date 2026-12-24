#!/system/bin/sh
# K-D-act (W-339 draft, phase 1 = su-эквивалент KvantBridge):
# Системный контроллер действий KVANT OS. Вызывается brain'ом (main.py) через su:
#   su -c "sh /data/adb/modules/kvant_boot_layer/kquant_actions.sh ui.tap 540 1200"
# Гейт безопасности W-337: whitelist действий, всё остальное — honeypot с аудитом,
# полный журнал вызовов в actions.log. Секретов не содержит (правило 0.4).
#
# Карта соответствия (функция Кванта -> системная команда):
#   ui.tap x y            -> input tap x y
#   ui.swipe x1 y1 x2 y2 [ms] -> input swipe ...
#   ui.text "str"         -> input text "str" (ASCII; кириллица через input не вводится)
#   ui.key <KEYCODE>      -> input keyevent <KEYCODE>
#   ui.back / ui.home     -> input keyevent 4 / 3
#   sys.window            -> dumpsys window windows | grep mFocusedApp|mFocusedWindow
#   sys.window.full       -> dumpsys window windows
#   sys.settings.get ns k -> settings get ns k
#   sys.settings.put ns k v -> settings put ns k v
#   sys.screencap [out]   -> screencap -p <out|tmp/screencap_TS.png>
#   sys.props             -> getprop (только чтение)
#
# Вне whitelist (запрещено): pm install/uninstall, am start/force-stop,
# rm/mv, mount, kill чужих процессов. Всё, что меняет систему всерьёз,
# проходит только через отдельную команду владельца.
KVANT_BASE_DIR="${KVANT_BASE_DIR:-/data/kvant}"
LOGDIR="${LOGDIR:-$KVANT_BASE_DIR/logs}"
LOG="${LOG:-$LOGDIR/actions.log}"
mkdir -p "$LOGDIR" 2>/dev/null || true
AUDIT(){ echo "[$(date '+%F %T')] $*" >> "$LOG" 2>/dev/null || true; }

ACT="${1:-}"; shift 2>/dev/null || true
AUDIT "call: $ACT $*"

case "$ACT" in
    ui.tap)
        if [ $# -eq 2 ]; then input tap "$1" "$2"; else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    ui.swipe)
        if [ $# -eq 4 ]; then input swipe "$1" "$2" "$3" "$4";
        elif [ $# -eq 5 ]; then input swipe "$1" "$2" "$3" "$4" "$5";
        else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    ui.text)
        if [ $# -eq 1 ]; then input text "$1"; else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    ui.key)
        if [ $# -eq 1 ]; then input keyevent "$1"; else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    ui.back) input keyevent 4 ;;
    ui.home) input keyevent 3 ;;
    sys.window)
        dumpsys window windows 2>/dev/null | grep -E 'mFocusedApp|mFocusedWindow|Window #' ;;
    sys.window.full)
        dumpsys window windows 2>/dev/null ;;
    sys.settings.get)
        if [ $# -eq 2 ]; then settings get "$1" "$2"; else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    sys.settings.put)
        if [ $# -eq 3 ]; then settings put "$1" "$2" "$3"; else AUDIT "DENY: bad-args ($#)"; echo "FAIL:bad-args"; exit 2; fi ;;
    sys.screencap)
        OUT="${1:-$KVANT_BASE_DIR/tmp/screencap_$(date +%s).png}"
        mkdir -p "$(dirname "$OUT")" 2>/dev/null || true
        screencap -p "$OUT" && echo "$OUT" ;;
    sys.props)
        getprop ;;
    *)
        AUDIT "HONEYPOT: недопустимое действие '$ACT' (W-337)"
        echo "FAIL:action-not-whitelisted"; exit 3 ;;
esac
AUDIT "done: $ACT"
exit 0
