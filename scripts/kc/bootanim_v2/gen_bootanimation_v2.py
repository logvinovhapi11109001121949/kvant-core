#!/usr/bin/env python3
"""KVANT OS bootanimation v2 (W-342): Obsidian & Amber, 1440x3200 @ 60fps.

Two parts (desc.txt):
  part0 — play once: geometric amber KVANT logo fades in on pure black,
          cyber "stabilization" jitter decays to zero, three kernel-init
          progress markers fill up, then the mark contracts into the ring.
  part1 — looped until boot completes: seamless "breathing" amber ring
          (pulse period == part length, so last frame == first frame).

Output: <out>/bootanimation.zip (ZIP_STORED only — Android bootanimation
requires uncompressed entries), desc.txt + part0/NNNN.png + part1/NNNN.png.

Reproducible: pure Pillow + numpy, no random seeds, no network, no secrets
(rule 0.4). Fail-closed: any error -> exit 1.
"""
import argparse
import math
import os
import sys
import zipfile

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
except Exception as e:  # noqa: BLE001
    print(f"FAIL: deps: {e}")
    sys.exit(1)

BLACK = (0, 0, 0)
AMBER = (255, 176, 0)       # #FFB000 — main accent
AMBER_DIM = (146, 100, 0)   # darker amber for secondary strokes
GRID = (26, 26, 26)         # faint #1A1A1A grid
WHITE_AMBER = (255, 205, 120)


def _font(size):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _dist_grid(w, h, cx, cy):
    """One-time distance field used by every frame (float32, cached)."""
    ys = (np.arange(h, dtype=np.float32) - cy)[:, None]
    xs = (np.arange(w, dtype=np.float32) - cx)[None, :]
    return np.hypot(xs, ys)


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _ring_layer(dist, r, thickness, color, glow_px=26.0, glow_gain=0.55):
    """Anti-aliased ring with soft outer glow, rendered on the dist grid."""
    d = np.abs(dist - r)
    core = _smoothstep((thickness * 0.5 + 1.2 - d) / 2.4)          # 1 inside stroke
    glow = np.exp(-(d - max(d.min(), 0)) ** 2 / (2 * glow_px ** 2)) if glow_px > 0 else 0.0
    glow = np.where(d > 0.0, glow, 0.0) * glow_gain
    a = np.clip(core + glow, 0.0, 1.0)[..., None]
    rgb = np.array(color, dtype=np.uint8)
    return rgb[None, None, :], a.astype(np.float32)


def _composite(base_rgb, rgb, alpha):
    return base_rgb * (1.0 - alpha) + rgb * alpha


def _hex_logo_layer(dist, r, thickness, color, rot=0.0):
    """Flat-color hexagonal mark, rasterized per-frame via polygon mask."""
    w = dist.shape[1]
    h = dist.shape[0]
    cx = w / 2.0
    cy = h / 2.0
    img = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(img)
    pts = [
        (
            cx + r * math.sin(rot + i * math.pi / 3.0),
            cy - r * math.cos(rot + i * math.pi / 3.0),
        )
        for i in range(6)
    ]
    d.polygon(pts, fill=0)
    d.line(pts + [pts[0]], fill=255, width=max(2, int(thickness)))
    a = np.asarray(img, dtype=np.float32) / 255.0
    rgb = np.array(color, dtype=np.uint8)
    return rgb[None, None, :], a[..., None]


def render_part0(dist, w, h, n, fps):
    """Play-once intro: logo reveal + stabilization + init markers + contract."""
    frames = []
    cx, cy = w / 2.0, h / 2.0
    R_HEX = min(w, h) * 0.16
    R_RING = R_HEX * 1.35
    TH = max(3.0, min(w, h) * 0.0035)
    font_big = _font(int(min(w, h) * 0.062))
    font_small = _font(int(min(w, h) * 0.018))
    labels = ["INIT KERNEL", "MOUNT KVANT", "LOAD MODEL"]
    for i in range(n):
        t = i / max(1, n - 1)
        img = np.zeros((h, w, 3), dtype=np.float32)

        # decaying "stabilization" jitter (cyber effect): x/y wobble dies out
        jx = (math.sin(i * 0.55) + math.sin(i * 1.13)) * 6.0 * (1.0 - t) ** 2
        jy = (math.cos(i * 0.71)) * 5.0 * (1.0 - t) ** 2

        reveal = _smoothstep((t - 0.02) / 0.55) if t < 0.6 else 1.0
        contract = _smoothstep((t - 0.80) / 0.20)  # last 20%: shrink into ring

        rot = 0.4 * (1.0 - t) ** 0.7
        rgb_h, a_h = _hex_logo_layer(dist, R_HEX * (1.0 - 0.55 * contract),
                                     TH, AMBER, rot)
        img = _composite(img, rgb_h, a_h * reveal)

        rgb_r, a_r = _ring_layer(dist, R_RING * (1.0 - 0.30 * contract),
                                 TH, AMBER_DIM, glow_px=22.0, glow_gain=0.45)
        img = _composite(img, rgb_r, a_r * (0.35 + 0.65 * reveal))

        # wordmark KVANT (vector text, no bitmap asset)
        pil = Image.fromarray(img.astype(np.uint8), "RGB")
        d = ImageDraw.Draw(pil)
        if reveal > 0.35:
            a_txt = int(255 * _smoothstep((reveal - 0.35) / 0.6))
            txt = "KVANT"
            bb = d.textbbox((0, 0), txt, font=font_big)
            tw, thh = bb[2] - bb[0], bb[3] - bb[1]
            tx = cx - tw / 2 + jx * 0.3
            ty = cy + R_RING + min(w, h) * 0.035 + jy * 0.2
            d.text((tx, ty), txt, font=font_big, fill=(a_txt, a_txt, a_txt))

        # three init markers fill over the part
        pil = pil.convert("RGBA")
        d = ImageDraw.Draw(pil)
        line_y = h - int(min(w, h) * 0.30)
        lw, lh = int(min(w, h) * 0.42), max(2, int(min(w, h) * 0.0028))
        for k, lab in enumerate(labels):
            prog = _smoothstep((t - (0.25 + 0.20 * k)) / 0.22)
            y0 = line_y + int(k * lh * 6)
            x0 = int(w * 0.16)
            d.rectangle([x0, y0, x0 + lw, y0 + lh], fill=(30, 24, 8, 255))
            d.rectangle([x0, y0, x0 + int(lw * prog), y0 + lh],
                        fill=(255, 176, 0, 255))
            if font_small is not None:
                d.text((x0, y0 + lh + int(min(w, h) * 0.008)), lab,
                       font=font_small, fill=(255, 176, 0, 160))
        frames.append(pil.convert("RGB"))
    return frames


def render_part1(dist, w, h, n, fps, period):
    """Looped breathing ring: r(t) pulses with the part period -> seamless."""
    frames = []
    R0 = min(w, h) * 0.13
    A = min(w, h) * 0.012
    TH = max(3.0, min(w, h) * 0.0030)
    for i in range(n):
        ph = 2.0 * math.pi * (i / n)  # 0..2pi: frame n-1 == frame 0 seamless
        r = R0 + A * math.sin(ph)
        glow_gain = 0.45 + 0.25 * math.sin(ph)
        img = np.zeros((h, w, 3), dtype=np.float32)
        rgb_r, a_r = _ring_layer(dist, r, TH, AMBER, glow_px=30.0,
                                 glow_gain=glow_gain)
        img = _composite(img, rgb_r, a_r)
        rgb_i, a_i = _ring_layer(dist, r * 0.72, TH * 0.6, AMBER_DIM,
                                 glow_px=12.0, glow_gain=0.30)
        img = _composite(img, rgb_i, a_i)
        frames.append(Image.fromarray(img.astype(np.uint8), "RGB"))
    return frames


def write_zip(frames_p0, frames_p1, out_dir, w, h, fps):
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, "bootanimation.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("desc.txt", f"{w} {h} {fps}\np 1 0 part0\np 0 0 part1\n")
        for name, frames in (("part0", frames_p0), ("part1", frames_p1)):
            for i, fr in enumerate(frames):
                tmp = os.path.join(out_dir, f".{name}_{i:04d}.png")
                fr.save(tmp, "PNG", optimize=False)
                z.write(tmp, f"{name}/{i:04d}.png")
                os.remove(tmp)
    size = os.path.getsize(zip_path)
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        bad = [i for i in infos if i.compress_type != zipfile.ZIP_STORED]
        if bad:
            print(f"FAIL: non-STORED entries: {len(bad)}")
            sys.exit(1)
        n0 = len([i for i in infos if i.filename.startswith("part0/")])
        n1 = len([i for i in infos if i.filename.startswith("part1/")])
        print(f"OK: bootanimation.zip size={size} frames part0={n0} part1={n1} entries=STORED")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=3200)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--part0-sec", type=float, default=1.5)
    ap.add_argument("--part1-sec", type=float, default=3.0)
    ap.add_argument("--scale", type=float, default=1.0,
                    help="test scale (e.g. 0.25) — smaller render for smoke checks")
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    w = int(a.width * a.scale) // 2 * 2
    h = int(a.height * a.scale) // 2 * 2
    n0 = max(2, int(a.part0_sec * a.fps))
    n1 = max(2, int(a.part1_sec * a.fps))
    if not (w > 0 and h > 0 and a.fps > 0):
        print("FAIL: bad params")
        sys.exit(1)
    dist = _dist_grid(w, h, w / 2.0, h / 2.0)
    p0 = render_part0(dist, w, h, n0, a.fps)
    p1 = render_part1(dist, w, h, n1, a.fps, a.part1_sec)
    write_zip(p0, p1, a.out, w, h, a.fps)


if __name__ == "__main__":
    main()
