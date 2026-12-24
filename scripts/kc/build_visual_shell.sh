#!/usr/bin/env bash
# W-342: build KvantLauncher + KvantOverlay + KvantThemeOverlay APKs.
# Ephemeral debug keystore is generated at runtime and NOT committed (rule 0.4).
# Fail-closed: missing toolchain -> exit 1. No network fetches, no secrets.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/visual_shell_dist"
ANDROID_JAR="${ANDROID_JAR:-}"

need() { command -v "$1" >/dev/null 2>&1; }
for tool in aapt2 javac d8 apksigner keytool zip; do
  need "$tool" || { echo "FAIL: no $tool in PATH (нужен Android SDK build-tools)"; exit 1; }
done
[ -n "$ANDROID_JAR" ] && [ -f "$ANDROID_JAR" ] || { echo "FAIL: ANDROID_JAR не задан (android.jar платформы)"; exit 1; }

rm -rf "$OUT"
mkdir -p "$OUT"

# ephemeral debug keystore (workspace-only, никогда не коммитится)
keytool -genkeypair -keystore "$OUT/.debug.keystore" -storepass kvant-debug \
  -keypass kvant-debug -alias kvant -keyalg RSA -keysize 2048 -validity 3650 \
  -dname "CN=Kvant Debug, O=Kvant Labs, C=RU" >/dev/null 2>&1

build_apk() { # $1 module dir  $2 package  $3 out apk
  local dir="$1" pkg="$2" apk="$3"
  local objs="$OUT/.objs/$pkg"
  rm -rf "$objs"; mkdir -p "$objs" "$objs/gen" "$objs/classes" "$objs/dexout"
  local resargs=()
  if [ -d "$dir/res" ]; then
    aapt2 compile --dir "$dir/res" -o "$objs/res.zip"
    resargs=(-R "$objs/res.zip" --auto-add-overlay)
  fi
  local assetargs=()
  if [ -d "$dir/assets" ]; then
    assetargs=(-A "$dir/assets")
  fi
  aapt2 link -o "$objs/base.apk" -I "$ANDROID_JAR" \
    --manifest "$dir/AndroidManifest.xml" "${resargs[@]}" "${assetargs[@]}" --java "$objs/gen"
  if [ -d "$dir/src" ]; then
    find "$dir/src" -name '*.java' > "$objs/sources.txt"
    if [ -s "$objs/sources.txt" ]; then
      javac -source 8 -target 8 -classpath "$ANDROID_JAR" \
        -d "$objs/classes" -encoding UTF-8 @"$objs/sources.txt" 2>/dev/null
      find "$objs/classes" -name '*.class' > "$objs/classes.txt"
      d8 --release --output "$objs/dexout" @"$objs/classes.txt"
    else
      echo "WARN: $pkg: src пуст, пропускаю dex"
    fi
  else
    echo "WARN: $pkg: нет src (ресурсный модуль)"
  fi
  cp "$objs/base.apk" "$OUT/${apk##*/}"
  if [ -f "$objs/dexout/classes.dex" ]; then
    ( cd "$objs/dexout" && zip -qj "$OUT/${apk##*/}" classes.dex )
  else
    echo "WARN: $pkg: без classes.dex"
  fi
  apksigner sign --ks "$OUT/.debug.keystore" --ks-pass pass:kvant-debug "$OUT/${apk##*/}"
  apksigner verify "$OUT/${apk##*/}" && echo "OK: $OUT/${apk##*/}"
}

build_apk "$HERE/kvantlauncher" com.kvant.launcher KvantLauncher.apk
build_apk "$HERE/kvantoverlay" com.kvant.overlay KvantOverlay.apk
build_apk "$HERE/kvant_theme_rro" com.kvant.theme.overlay KvantThemeOverlay.apk

rm -rf "$OUT/.objs"
ls -la "$OUT"
echo "OK: visual shell APKs собраны"
