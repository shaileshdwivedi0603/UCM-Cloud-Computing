"""Generates static/img/og-card.png, the 1200x630 image social sites show for links.

Re-run after changing your name or headline:
    python tools/make_og_card.py
Needs Pillow (pip install pillow). Reads the text from content/profile.yaml.
"""

from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "static" / "img" / "og-card.png"
W, H = 1200, 630


def font(names, size):
    # Use a nice system font if it's available, otherwise Pillow's built-in one
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def main():
    data = yaml.safe_load((ROOT / "content" / "profile.yaml").read_text(encoding="utf-8"))
    person = data["person"]

    img = Image.new("RGB", (W, H), "#0b1020")
    px = img.load()
    # Soft glow in the top-left corner, fading out smoothly (Gaussian falloff)
    import math
    for y in range(H):
        for x in range(0, W, 2):
            t = 0.55 * math.exp(-(((x / W - 0.1) / 0.45) ** 2 + ((y / H - 0.05) / 0.6) ** 2))
            r = int(11 + 60 * t); g = int(16 + 70 * t); b = int(32 + 110 * t)
            px[x, y] = (r, g, b)
            if x + 1 < W:
                px[x + 1, y] = (r, g, b)
    d = ImageDraw.Draw(img)

    # Subtle grid
    for x in range(0, W, 48):
        d.line([(x, 0), (x, H)], fill=(24, 32, 58))
    for y in range(0, H, 48):
        d.line([(0, y), (W, y)], fill=(24, 32, 58))

    sans_bold = font(["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"], 84)
    sans = font(["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"], 38)
    mono = font(["consolab.ttf", "consola.ttf", "DejaVuSansMono.ttf"], 30)

    # Brand mark
    d.rounded_rectangle([80, 80, 160, 160], radius=18, fill="#7c9cff")
    d.text((120, 120), person.get("initials", "SD"), font=mono, fill="#0b1020", anchor="mm")

    d.text((80, 250), person["name"], font=sans_bold, fill="#e8ecf6")
    current = next((c["company"] for c in data.get("experience", [])
                    if any(str(r.get("end", "")).lower() == "present" for r in c["roles"])), "")
    d.text((80, 360), person["headline"] + (f"  ·  {current}" if current else ""), font=sans, fill="#7c9cff")
    tags = "  ·  ".join(person.get("headline_tags", [])[:3])  # 3 fit comfortably in 1200px
    d.text((80, 425), tags, font=font(["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"], 28), fill="#9aa5c0")

    # Status line, matching the site's footer
    d.ellipse([80, 532, 98, 550], fill="#3ddc97")
    d.text((112, 541), "all systems operational", font=mono, fill="#3ddc97", anchor="lm")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
