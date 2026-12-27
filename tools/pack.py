"""Pack real renders into local texture atlases. Blender is only needed to regenerate them."""

import argparse
from pathlib import Path

from PIL import Image

DEST = Path(__file__).resolve().parents[1] / "kite" / "assets"
NAMES = ["Kite", "Mochi", "Maple", "Bean", "Pip", "Biscuit"]
POSES = [
    f"{name}-{idx}"
    for name, n in [("idle", 12), ("listen", 6), ("speak", 6), ("think", 4), ("pause", 1)]
    for idx in range(0, 12, 12 // n)
]


def pack(motion, still):
    DEST.mkdir(exist_ok=True)
    for name in NAMES:
        atlas = Image.new("RGBA", (176 * 6, 176 * 5))
        for i, pose in enumerate(POSES):
            with Image.open(motion / f"{name}-{pose}.png") as im:
                assert im.size == (176, 176)
                atlas.paste(im, (176 * (i % 6), 176 * (i // 6)))
        atlas.save(DEST / (name + ".webp"), quality=93, method=5)
        with Image.open(still / (name + "-idle-0.png")) as im:
            im.save(DEST / (name + "-icon.webp"), quality=97, method=5)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Pass output directories from tools/plush.py")
    p.add_argument("motion", type=Path)
    p.add_argument("still", type=Path)
    args = p.parse_args()
    pack(args.motion, args.still)
