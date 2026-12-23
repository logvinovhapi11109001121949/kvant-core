#!/usr/bin/env python3
"""K-D: запасной генератор KVANT OS bootanimation (1440x3200, 15 fps).

Используется, если оригинальная анимация владельца недоступна по публичному
ключу (scripts/kc/bootanim_key.txt). Стиль — как у оригинала: чёрный фон,
янтарное (224,160,64) свечение, слово KVANT OS. part0 — интро (60 кадров,
1 проход), part1 — цикл (24 кадра). Требует Pillow (ставится при отсутствии).
"""
import io
import math
import random
import sys
from pathlib import Path

W, H, FPS = 1440, 3200, 15
N_INTRO, N_LOOP = 60, 24
AMBER = (224, 160, 64)
AMBER_HI = (255, 205, 125)
BG_TOP = (5, 6, 12)
BG_BOT = (0, 0, 0)


def main(out_path):
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ImportError:
        import subprocess
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet",
             "--break-system-packages", "pillow"],
            check=True,
        )
        from PIL import Image, ImageDraw, ImageFilter, ImageFont

    rng = random.Random(2212)

    grad = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        grad.putpixel((0, y), (
            BG_BOT[0] + int(BG_TOP[0] * (1 - t)),
            BG_BOT[1] + int(BG_TOP[1] * (1 - t)),
            BG_BOT[2] + int(BG_TOP[2] * (1 - t)),
        ))
    bg = grad.resize((W, H))

    def glow_sprite(radius, color):
        d = radius * 2
        mask = Image.new("L", (d, d), 0)
        px = mask.load()
        for yy in range(d):
            dy = yy - radius
            for xx in range(d):
                dx = xx - radius
                r = math.hypot(dx, dy) / radius
                if r < 1.0:
                    px[xx, yy] = int(255 * (1.0 - r) ** 2.4)
        solid = Image.new("RGB", (d, d), color)
        solid.putalpha(mask)
        return solid

    sprite_big = glow_sprite(26, AMBER)
    sprite_core = glow_sprite(10, AMBER_HI)
    sprite_dim = glow_sprite(16, AMBER)

    cx, cy = W // 2, int(H * 0.56)
    nodes = [(0.0, 0.0, 1.0)]
    for k in range(6):
        a = math.pi / 3 * k
        nodes.append((math.cos(a) * 0.9, math.sin(a) * 0.9, 0.85))
    for k in range(12):
        a = math.pi / 6 * k
        nodes.append((math.cos(a) * 1.8, math.sin(a) * 1.8, 0.5))
    R = 250.0
    jitter = [(rng.uniform(-0.04, 0.04), rng.uniform(-0.04, 0.04)) for _ in nodes]

    font = None
    for cand in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ):
        p = Path(cand)
        if p.is_file():
            font = ImageFont.truetype(cand, 168)
            break
    if font is None:
        raise RuntimeError("шрифт DejaVu не найден")

    word_layer = Image.new("L", (W, H), 0)
    ImageDraw.Draw(word_layer).text(
        (W // 2, int(H * 0.38)), "KVANT OS", fill=255, font=font, anchor="mm"
    )
    box = word_layer.getbbox()
    gx0, gy0 = max(0, box[0] - 40), max(0, box[1] - 40)
    gx1, gy1 = min(W, box[2] + 40), min(H, box[3] + 40)
    word_crop = word_layer.crop((gx0, gy0, gx1, gy1))
    word_glow_crop = word_crop.filter(ImageFilter.GaussianBlur(14))

    def stamp(sprite, color, x, y, gain):
        if gain <= 0.03:
            return
        alpha = sprite.getchannel("A").point(lambda v: int(v * min(1.0, gain)))
        layer = Image.new("RGBA", sprite.size, color + (0,))
        layer.putalpha(alpha)
        frame.paste(layer, (int(x) - sprite.width // 2, int(y) - sprite.height // 2), layer)

    def frame_render(t, loop):
        frame = bg.copy()
        if loop:
            angle, scale = 0.0, 1.0
            pulse = 0.5 + 0.5 * math.sin(2 * math.pi * t)
            word_a = 0.82 + 0.18 * pulse
            node_gain = 0.65 + 0.35 * pulse
            ring_gain = 0.55 + 0.45 * pulse
        else:
            angle = -0.5 * (1 - t) ** 1.7
            scale = 0.3 + 0.7 * t ** 0.75
            pulse = 0.0
            word_a = max(0.0, (t - 0.55) / 0.45)
            node_gain = 1.0
            ring_gain = 0.3 + 0.7 * t
        cos_a, sin_a = math.cos(angle), math.sin(angle)

        rx0, ry0 = int(cx - R * scale * 2.1), int(cy - R * scale * 2.1)
        rw = int(R * scale * 4.2) + 60
        ring = Image.new("L", (rw, rw), 0)
        hr = R * scale * 1.6
        cc = rw // 2
        pts = [
            (cc + math.cos(math.pi / 3 * k) * hr, cc + math.sin(math.pi / 3 * k) * hr)
            for k in range(6)
        ]
        ImageDraw.Draw(ring).line(pts + [pts[0]], fill=255, width=6)
        ring_blur = ring.filter(ImageFilter.GaussianBlur(10))
        frame.paste(
            Image.new("RGB", (rw, rw), AMBER),
            (rx0, ry0),
            ring_blur.point(lambda v: int(v * ring_gain * 0.6)),
        )
        frame.paste(
            Image.new("RGB", (rw, rw), AMBER_HI),
            (rx0, ry0),
            ring_blur.point(lambda v: int(v * ring_gain * 0.35)),
        )

        for (nx, ny, g), (jx, jy) in zip(nodes, jitter):
            x = cx + (nx * cos_a - ny * sin_a) * R * scale + jx * R * scale
            y = cy + (nx * sin_a + ny * cos_a) * R * scale + jy * R * scale
            gain = (node_gain * (0.55 + 0.45 * g)) + (0.35 if not loop else 0.0)
            if nx == 0 and ny == 0:
                stamp(sprite_core, AMBER_HI, x, y, min(1.0, gain + 0.3))
                stamp(sprite_big, AMBER, x, y, gain)
            elif g > 0.6:
                stamp(sprite_big, AMBER, x, y, gain)
            else:
                stamp(sprite_dim, AMBER, x, y, gain)

        if word_a > 0.0:
            frame.paste(
                Image.new("RGB", (gx1 - gx0, gy1 - gy0), AMBER),
                (gx0, gy0),
                word_glow_crop.point(lambda v: int(v * word_a * 0.7)),
            )
            frame.paste(
                Image.new("RGB", (gx1 - gx0, gy1 - gy0), AMBER_HI),
                (gx0, gy0),
                word_crop.point(lambda v: int(v * word_a)),
            )
        return frame

    intro, loop_f = [], []
    for i in range(N_INTRO):
        intro.append(frame_render(i / (N_INTRO - 1), False))
    for i in range(N_LOOP):
        loop_f.append(frame_render(i / N_LOOP, True))

    import zipfile
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_STORED) as z:
        z.writestr("desc.txt", f"{W} {H} {FPS}\np 1 0 part0\np 0 0 part1\n")
        for i, im in enumerate(intro):
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            z.writestr(f"part0/img_{i:04d}.png", buf.getvalue())
        for i, im in enumerate(loop_f):
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            z.writestr(f"part1/img_{i:04d}.png", buf.getvalue())
    print(f"K-D: bootanimation сгенерирован: {out_path} ({out_path.stat().st_size} байт)")
