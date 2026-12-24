import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

KC_DIR = Path(__file__).resolve().parent.parent / "kc"
FULL_OS = (KC_DIR / "FULL_OS.flag").is_file()

# Подстроки имён сервисов, которые не должны стартовать в headless-профиле K0.
DENY_SUBSTR = ("zygote", "surfaceflinger", "system_server")

SERVICE_RE = re.compile(r"^service\s+(\S+)")
INDENT_RE = re.compile(r"^[ \t]")


def find_block_end(lines, start):
    """Индекс последней строки блока сервиса, начинающегося на start."""
    i = start + 1
    while i < len(lines):
        s = lines[i].strip()
        if s and not INDENT_RE.match(lines[i]):
            return i - 1
        i += 1
    return len(lines) - 1


def patch_file(path: Path, dry_run: bool):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"skip {path}: {e}")
        return []

    lines = text.splitlines()
    out = []
    patched = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        m = SERVICE_RE.match(stripped) if stripped and not stripped.startswith("#") else None
        out.append(line)
        if m:
            name = m.group(1)
            end = find_block_end(lines, i)
            already = any(lines[j].strip() == "disabled" for j in range(i + 1, end + 1))
            if any(s in name for s in DENY_SUBSTR):
                if not already:
                    out.append("    disabled")
                    patched.append(name)
                else:
                    patched.append(name + " (already disabled)")
        i += 1

    if patched and not dry_run:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return patched


def inject_kvant_layer(mount: Path, dry_run: bool):
    """K-C: вшить слой KVANT (W-338a v3) из scripts/kc, если он есть в репо."""
    boot = KC_DIR / "kvant-boot-sys.sh"
    keeper = KC_DIR / "kquant-keeper"
    soul = KC_DIR / "soul"
    rc = KC_DIR / "kvant_boot.rc"
    need = [boot, keeper, rc, soul / "autonomy.yaml", soul / "VERSION", soul / "kvant.prop"]
    missing = [str(p) for p in need if not p.is_file()]
    if missing:
        if dry_run:
            print(f"K-C: слой в репо неполный, пропускаю (нет: {', '.join(missing)})")
        return False

    if dry_run:
        print("K-C: слой готов к вшиванию (dry-run образ не меняет)")
        return True

    sysdir = mount / "system" if (mount / "system").is_dir() else mount
    if not sysdir.is_dir():
        print(f"FAIL: нет {sysdir} — это system-образ GSI?")
        sys.exit(1)
    kv = sysdir / "kvant"
    (kv / "soul").mkdir(parents=True, exist_ok=True)

    def inst(s, d, mode):
        shutil.copyfile(s, d)
        os.chmod(d, mode)
        os.chown(d, 0, 0)
        print(f"installed {d} ({oct(mode)})")

    inst(boot, kv / "kvant-boot.sh", 0o755)
    inst(keeper, sysdir / "bin" / "kquant-keeper", 0o755)
    for f in ("VERSION", "autonomy.yaml", "kvant.prop"):
        inst(soul / f, kv / "soul" / f, 0o644)
    inst(rc, sysdir / "etc" / "init" / "kvant_boot.rc", 0o644)

    # r12 (W-340): голосовой контур + флаг FULL_OS (мягкая установка — новые
    # артефакты не обязательны для вшитого слоя r11-совместимости).
    voice_rc = KC_DIR / "kvant_voice.rc"
    voice_boot = KC_DIR / "voice_boot.sh"
    flag = KC_DIR / "FULL_OS.flag"
    if voice_rc.is_file():
        inst(voice_rc, sysdir / "etc" / "init" / "kvant_voice.rc", 0o644)
    else:
        print("WARN: kvant_voice.rc нет в репо — голосовой контур r12 не вшивается")
    if voice_boot.is_file():
        inst(voice_boot, kv / "voice_boot.sh", 0o755)
    else:
        print("WARN: voice_boot.sh нет в репо — контур r12 не вшивается")
    # Флаг FULL_OS вшивается только если сборка FULL_OS (флаг определяет режим).
    if flag.is_file():
        inst(flag, kv / "FULL_OS.flag", 0o644)
        print("K-C: FULL_OS.flag вшит в /system/kvant (режим полной ОС)")
    else:
        print("K-C: спайк-режим — FULL_OS.flag не вшивается")

    for c in (
        kv / "kvant-boot.sh",
        sysdir / "bin" / "kquant-keeper",
        kv / "soul" / "autonomy.yaml",
        sysdir / "etc" / "init" / "kvant_boot.rc",
    ):
        if not c.is_file():
            print(f"FAIL: после инжекта не появился {c}")
            sys.exit(1)

    print("OK: слой KVANT (K-C) вшит: /system/kvant, /system/bin/kquant-keeper, kvant_boot.rc")
    return True


def try_download_bootanim(out: Path):
    """K-D: скачать оригинальный bootanimation по публичному ключу Диска."""
    key_file = KC_DIR / "bootanim_key.txt"
    if not key_file.is_file():
        return None
    key = key_file.read_text().strip()
    if not key:
        return None
    req = subprocess.run(
        ["curl", "-sS", "--get", "--data-urlencode", "public_key=" + key,
         "https://cloud-api.yandex.net/v1/disk/public/resources/download"],
        capture_output=True, text=True,
    )
    if req.returncode != 0:
        print("K-D: cloud-api недоступен — fallback на генератор")
        return None
    try:
        href = json.loads(req.stdout)["href"]
    except (ValueError, KeyError):
        print("K-D: не разобрал ответ cloud-api — fallback на генератор")
        return None
    dl = subprocess.run(
        ["curl", "-L", "--fail", "--retry", "3", "--connect-timeout", "30",
         "-o", str(out), href],
        capture_output=True, text=True,
    )
    if dl.returncode != 0 or not out.is_file():
        print("K-D: скачать оригинальный bootanimation не удалось — fallback на генератор")
        return None
    md5_file = KC_DIR / "bootanim_md5.txt"
    if md5_file.is_file():
        expected = md5_file.read_text().strip().split()[0].lower()
        actual = hashlib.md5(out.read_bytes()).hexdigest()
        if actual != expected:
            print(f"FAIL: md5 bootanimation {actual} != {expected} — fail-closed")
            sys.exit(1)
        print(f"K-D: bootanimation скачан, md5 ok ({expected})")
    else:
        print("K-D: bootanimation скачан (md5-файла нет — пропускаю проверку)")
    return out


SEP_CIL_BLOCK = """
; --- KVANT OS layer (r12): домен сервисов слоя (W-335/W-340) ---
; permissive: нарушения логгируются, но не блокируются (W-337)
(type kvant_t)
(typeattributeset domain (kvant_t))
(permissive kvant_t)
; r12 (W-340): аппаратные ускорители и периферия. Внесены ТОЛЬКО типы, объявленные
; в базовой plat_sepolicy.cil (проверено grep'ом по базе LineageOS-23.2 GSI).
; Vendor-специфичные домены (FASTRPC/CDSP/ADSP Hexagon, kgsl-контексты HyperOS) в
; plat-политику НЕ вносятся: их нет в платформе, secilc сломал бы загрузку политики.
; Пока kvant_t permissive — доступ не блокируется; правила готовят W-337 (enforcing).
(allow kvant_t gpu_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow kvant_t dmabuf_heap_device (chr_file (ioctl read write getattr lock map open watch watch_reads)))
(allow kvant_t dmabuf_heap_device (dir (ioctl read getattr lock open watch watch_reads search)))
(allow kvant_t dmabuf_system_heap_device (chr_file (ioctl read write getattr lock map open watch watch_reads)))
(allow kvant_t dmabuf_system_secure_heap_device (chr_file (ioctl read write getattr lock map open watch watch_reads)))
(allow kvant_t graphics_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow kvant_t video_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow kvant_t video_device (dir (ioctl read getattr lock open watch watch_reads search)))
(allow kvant_t audio_device (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow kvant_t audio_device (dir (ioctl read getattr lock open watch watch_reads search)))
(allow kvant_t vendor_file (dir (ioctl read getattr lock open watch watch_reads search)))
(allow kvant_t vendor_file (file (ioctl read getattr lock map open watch watch_reads)))
"""


def _sysroot_for(mount: Path) -> Path:
    return mount / "system" if (mount / "system").is_dir() else mount


def apply_sepolicy(mount: Path, dry_run: bool):
    """r10: домен kvant_t для сервисов слоя. Без него init не поднимает сервис:
    typetransition init->system_file нет ни в AOSP, ни в GSI-политике.
    plat_sepolicy_and_mapping.sha256 не трогаем: его расхождение с vendor-копией
    заставляет init пересобрать политику из .cil — наш тип встанет."""
    cil = _sysroot_for(mount) / "etc" / "selinux" / "plat_sepolicy.cil"
    if not cil.is_file():
        print(f"FAIL: нет {cil} — sepolicy слоя не добавить, сервисы не поднимутся")
        sys.exit(1)
    if dry_run:
        print("SEPOLICY: kvant_t — dry-run")
        return
    text = cil.read_text(encoding="utf-8", errors="replace")
    if "KVANT OS layer (r12)" in text:
        print("SEPOLICY: kvant_t r12 уже есть")
        return
    if "(type kvant_t)" in text:
        # legacy r10-блок (сервисы слоя без права на ускорители) — заменяем на r12
        legacy = re.search(r"; --- KVANT OS layer \(r10\).*\Z", text, re.S)
        if legacy:
            text = text[: legacy.start()] + SEP_CIL_BLOCK
            print("SEPOLICY: блок kvant_t обновлён r10 -> r12")
        else:
            print("SEPOLICY: kvant_t есть, legacy-блок не найден — пропускаю (fail-closed)")
            return
    else:
        text += SEP_CIL_BLOCK
    tmp = cil.with_name(cil.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    try:
        os.chown(tmp, 0, 0)
    except PermissionError:
        print("WARN: chown не удался (нет root) — владелец не сменён")
    os.replace(tmp, cil)
    if "KVANT OS layer (r12)" not in cil.read_text(encoding="utf-8", errors="replace"):
        print("FAIL: блок r12 не записался в plat_sepolicy.cil")
        sys.exit(1)
    print("OK: plat_sepolicy.cil дополнен доменом kvant_t (r12: ускорители + периферия, permissive)")


def fix_metadata_rc(mount: Path, dry_run: bool):
    """r10: 00-fix-metadata.rc ссылается на несуществующий в политике
    phhsu_daemon — exec умирает. Переводим на наш permissive-домен kvant_t."""
    p = _sysroot_for(mount) / "etc" / "init" / "00-fix-metadata.rc"
    if not p.is_file():
        print("METADATA-RC: 00-fix-metadata.rc не в образе — пропускаю")
        return
    if dry_run:
        print("METADATA-RC: 00-fix-metadata.rc — dry-run")
        return
    text = p.read_text(encoding="utf-8", errors="replace")
    if "phhsu_daemon" not in text:
        print("METADATA-RC: phhsu_daemon уже отсутствует — пропускаю")
        return
    text = text.replace("u:r:phhsu_daemon:s0", "u:r:kvant_t:s0")
    tmp = p.with_suffix(".rc.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)
    try:
        os.chown(tmp, 0, 0)
    except PermissionError:
        print("WARN: chown не удался (нет root) — владелец не сменён")
    os.replace(tmp, p)
    print("OK: 00-fix-metadata.rc: exec-контекст phhsu_daemon -> kvant_t")


def apply_bootanimation(mount: Path, dry_run: bool):
    if dry_run:
        print("K-D: bootanimation — dry-run")
        return
    tmp = Path("/tmp") / "kvant_bootanimation.zip"
    src = try_download_bootanim(tmp)
    if src is None:
        sys.path.insert(0, str(KC_DIR))
        try:
            from gen_bootanimation import main as gen_main
            gen_main(tmp)
            src = tmp
        except SystemExit:
            raise
        except Exception as e:
            print(f"WARN: генератор bootanimation не сработал ({e}) — остаётся заводская анимация GSI")
            return
    from debloat_brand import install_bootanim
    install_bootanim(mount, str(src))


def _find_sysroot(mount: Path):
    """Находит корень system-раздела в образе (раскладки GSI бывают разные)."""
    roots = [mount / "system", mount]
    # основной вариант: build.prop в корне system-раздела (+ рядом etc/init)
    for root in roots:
        if (root / "build.prop").is_file() and (root / "etc" / "init").is_dir():
            return root
    # старые раскладки: build.prop в etc/
    for root in roots:
        if (root / "etc" / "build.prop").is_file() and (root / "etc" / "init").is_dir():
            return root
    out = subprocess.run(
        ["find", str(mount), "-maxdepth", "5", "-name", "build.prop",
         "-not", "-path", "*/kvant/*"],
        capture_output=True, text=True,
    )
    hits = [p for p in out.stdout.split() if p]
    for h in sorted(hits, key=lambda p: -len(p)):
        d = Path(h).parent
        if (d / "etc" / "init").is_dir():
            return d
    print("FAIL: не нашёл build.prop рядом с etc/init — неожиданная раскладка образа")
    for h in hits:
        print("  кандидат:", h)
    if not hits:
        print("  find ничего не вернул:", out.stdout.strip() or "(пусто)")
    sys.exit(1)


def _run_number_from_parent_env():
    """sudo не передаёт env дочернему процессу (инцидент r9: в образе остался
    дефолтный 'r7'), но собственный environ sudo — нашего родителя — сохраняет.
    Читаем GITHUB_RUN_NUMBER из /proc/<ppid>/environ (в CI читает root)."""
    try:
        raw = open(f"/proc/{os.getppid()}/environ", "rb").read()
    except OSError:
        return None
    for kv in raw.split(b"\0"):
        if kv.startswith(b"GITHUB_RUN_NUMBER="):
            try:
                return kv.split(b"=", 1)[1].decode("utf-8")
            except (UnicodeDecodeError, ValueError):
                return None
    return None


def resolve_build_tag() -> str:
    """r10: номер сборки — GITHUB_RUN_NUMBER. Приоритет: собственный env →
    environ родителя (sudo) → git ls-remote по тегам релиза (+1 от максимума) →
    публичный API релизов (+1) → 'r-dev'. Указывает на тот же номер, что и тег
    релиза, который workflow создаёт из GITHUB_RUN_NUMBER."""
    env = os.environ.get("GITHUB_RUN_NUMBER") or _run_number_from_parent_env()
    if env and re.fullmatch(r"\d+", env):
        return f"r{env}"
    try:
        repo_root = KC_DIR.parent.parent
        out = subprocess.run(
            ["git", "ls-remote", "--tags", "origin", "refs/tags/w335-spike-r*"],
            cwd=str(repo_root), capture_output=True, text=True, timeout=30,
        )
        nums = []
        for line in out.stdout.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            m = re.fullmatch(r"refs/tags/w335-spike-r(\d+)", parts[1])
            if m:
                nums.append(int(m.group(1)))
        if nums:
            nxt = f"r{max(nums) + 1}"
            print(f"BUILD-TAG: максимальный тег в origin r{max(nums)} — используем {nxt}")
            return nxt
    except Exception as e:
        print(f"WARN: ls-remote не сработал ({e})")
    try:
        import json as _json
        import urllib.request
        req = urllib.request.Request(
            "https://api.github.com/repos/logvinovhapi11109001121949/kvant-core/releases?per_page=1",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "kvant-core"},
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            rel = _json.load(r)
        tag = rel[0]["tag_name"]
        m = re.fullmatch(r"w335-spike-r(\d+)", tag)
        if m:
            nxt = f"r{int(m.group(1)) + 1}"
            print(f"BUILD-TAG: последний релиз {tag} — используем {nxt}")
            return nxt
    except Exception as e:
        print(f"WARN: не удалось определить номер сборки из релизов ({e}) — тег 'r-dev'")
    return "r-dev"


def apply_full_os_branding(mount: Path, dry_run: bool, build_tag: str):
    """K-D: брендинг KVANT OS + debloat + bootanimation (только FULL_OS)."""
    if dry_run:
        print("K-D: брендинг/debloat/bootanimation — dry-run, образ не меняется")
        return
    sysroot = _find_sysroot(mount)
    print(f"K-D: корень system: {sysroot}")
    if not (sysroot / "etc" / "init").is_dir():
        print(f"FAIL: нет {sysroot / 'etc' / 'init'} — неожиданная раскладка образа")
        sys.exit(1)
    build_prop = sysroot / "build.prop"
    if not build_prop.is_file():
        alt = sysroot / "etc" / "build.prop"
        if alt.is_file():
            build_prop = alt
        else:
            print(f"FAIL: нет {build_prop} — брендинг не применить")
            sys.exit(1)

    sys.path.insert(0, str(KC_DIR))
    from debloat_brand import debloat, rewrite_build_prop
    rewrite_build_prop(build_prop, build_tag)
    debloat(mount)
    apply_bootanimation(mount, dry_run)
    print(f"OK: K-D брендинг KVANT OS применён ({build_tag})")


def main():
    ap = argparse.ArgumentParser(description="Denylist + инжект слоя KVANT + брендинг KVANT OS")
    ap.add_argument("mount", help="точка монтирования system-образа")
    ap.add_argument("--dry-run", action="store_true", help="показать, что будет изменено")
    args = ap.parse_args()

    if FULL_OS:
        print("FULL_OS: denylist НЕ применяется (полная сборка), слой KVANT вшивается")
    else:
        init_dir = Path(args.mount) / "system" / "etc" / "init"
        if not init_dir.is_dir():
            init_dir = Path(args.mount) / "etc" / "init"
        if not init_dir.is_dir():
            print(f"FAIL: нет {init_dir} — это system-образ GSI? Проверь монтирование.")
            sys.exit(1)

        report = {}
        for rc in sorted(init_dir.rglob("*.rc")):
            res = patch_file(rc, args.dry_run)
            if res:
                report[str(rc)] = res

        if not report:
            print("FAIL: ни один запрещённый сервис не найден — fail-closed")
            sys.exit(1)

        for path, names in sorted(report.items()):
            uniq = []
            for n in names:
                if n not in uniq:
                    uniq.append(n)
            print(f"patched {path}: {', '.join(uniq)}")
        print("OK: denylist применён" if not args.dry_run else "OK: dry-run завершён")

    # K-C: слой из scripts/kc (если есть) — тем же sudo-контекстом, той же mount-сессией
    inject_kvant_layer(Path(args.mount), args.dry_run)

    # r10: домен kvant_t в политике + контекст 00-fix-metadata.rc
    apply_sepolicy(Path(args.mount), args.dry_run)
    fix_metadata_rc(Path(args.mount), args.dry_run)

    # K-D: FULL_OS — брендинг KVANT OS + debloat + bootanimation
    if FULL_OS:
        apply_full_os_branding(Path(args.mount), args.dry_run, resolve_build_tag())

        # W-342 (r15): визуальная оболочка — фирменный bootanim v2 (Obsidian &
        # Amber) + APK visual shell. Отдельный fail-soft модуль: любые проблемы
        # W-342 — WARN и продолжение, образ остаётся валидным (см. w342_install.py).
        w342 = KC_DIR / "w342_install.py"
        if w342.is_file():
            cmd = [sys.executable, str(w342), str(Path(args.mount))]
            if args.dry_run:
                cmd.append("--dry-run")
            r = subprocess.run(cmd)
            if r.returncode != 0:
                print("WARN: w342_install.py вернул ошибку — сборка продолжается")
        else:
            print("WARN: scripts/kc/w342_install.py нет — visual shell не вшит")


if __name__ == "__main__":
    main()
