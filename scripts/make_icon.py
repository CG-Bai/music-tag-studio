"""Generate high-DPI Windows voice.ico matching app/static/voice.svg using Pillow."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def draw_voice_icon(size: int) -> Image.Image:
    # Supersample 4x for razor-sharp anti-aliasing
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # White rounded square background badge so icon pops on both dark & light Windows taskbars
    pad = int(s * 0.06)
    bg_radius = int(s * 0.22)
    draw.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=bg_radius,
        fill=(255, 255, 255, 255),
    )

    # Dark slate rounded border matching voice.svg
    fg = (30, 41, 59, 255)
    frame_pad = int(s * 0.13)
    frame_radius = int(s * 0.19)
    stroke = max(2, int(s * 0.075))
    draw.rounded_rectangle(
        [frame_pad, frame_pad, s - frame_pad, s - frame_pad],
        radius=frame_radius,
        outline=fg,
        width=stroke,
    )

    # 5 symmetric vertical rounded waveform bars matching voice.svg (14, 19, 24, 29, 34 on 48x48)
    bars = [
        (14 / 48, 21 / 48, 27 / 48),
        (19 / 48, 17 / 48, 31 / 48),
        (24 / 48, 13 / 48, 35 / 48),
        (29 / 48, 17 / 48, 31 / 48),
        (34 / 48, 21 / 48, 27 / 48),
    ]
    bar_w = max(2, int(s * 0.072))
    r = bar_w // 2
    for fx, fy1, fy2 in bars:
        cx = int(s * fx)
        y1 = int(s * fy1)
        y2 = int(s * fy2)
        draw.rounded_rectangle([cx - r, y1, cx + r, y2], radius=r, fill=fg)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    out_path = Path(__file__).resolve().parent.parent / "app" / "static" / "voice.ico"
    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = draw_voice_icon(256)
    base.save(out_path, format="ICO", sizes=[(sz, sz) for sz in sizes])
    print(f"Generated {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
