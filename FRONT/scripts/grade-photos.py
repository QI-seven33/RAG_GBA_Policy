#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把城市影像统一调色后重新导出。

之前调色是页面上挂一层 CSS filter，滚动时浏览器要反复重算滤镜，
直接把帧率拖垮。现在把调色烘进文件，页面里不再有 filter。

用法（需要装了 Pillow 的解释器）：
    E:/Python/python.exe scripts/grade-photos.py

做的事：
1. 原始文件先备份到 design-archive/photo-originals-20261106/
2. 降饱和 + 提对比 + 轻微偏暖，让不同天气、不同来源的照片落进同一色温
3. 最长边压到 1920（全屏用的照片不再需要 2560）
4. 从同一张源图重新导出 -1200 与 -640 两档
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageEnhance

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "public" / "explore-assets"
BACKUP = ROOT / "design-archive" / "photo-originals-20261106"

MAX_W = 1920
VARIANTS = ((1200, 80), (640, 78))
FULL_QUALITY = 82


def is_variant(path: Path) -> bool:
    stem = path.stem
    return stem.endswith("-640") or stem.endswith("-1200")


def grade(image: Image.Image) -> Image.Image:
    image = image.convert("RGB")
    image = ImageEnhance.Color(image).enhance(0.74)
    image = ImageEnhance.Contrast(image).enhance(1.05)
    image = ImageEnhance.Brightness(image).enhance(1.02)

    # 轻微偏暖：红抬一点、蓝收一点，冷调照片才不会比暖调照片跳出来
    red, green, blue = image.split()
    red = red.point(lambda v: min(255, int(v * 1.018)))
    blue = blue.point(lambda v: int(v * 0.972))
    return Image.merge("RGB", (red, green, blue))


def resize(image: Image.Image, width: int) -> Image.Image:
    if image.width <= width:
        return image
    height = round(image.height * width / image.width)
    return image.resize((width, height), Image.LANCZOS)


def main() -> int:
    sources = sorted(p for p in ASSETS.glob("*.webp") if not is_variant(p))
    if not sources:
        print("没有找到源图")
        return 1

    BACKUP.mkdir(parents=True, exist_ok=True)
    for src in sources:
        target = BACKUP / src.name
        if not target.exists():
            shutil.copy2(src, target)

    widths: dict[str, int] = {}
    for src in sources:
        with Image.open(src) as raw:
            full = grade(raw)
        full = resize(full, MAX_W)
        full.save(src, "WEBP", quality=FULL_QUALITY, method=6)
        widths[src.stem] = full.width

        for width, quality in VARIANTS:
            variant = ASSETS / f"{src.stem}-{width}.webp"
            resize(full, width).save(variant, "WEBP", quality=quality, method=6)

        print(f"{src.stem:16s} {full.width}x{full.height}  {src.stat().st_size // 1024}KB")

    # 把真实宽度回写到内容模型，srcset 的描述符才不会说谎
    content = (ROOT / "src" / "content.ts").read_text(encoding="utf-8")
    patched = content
    for base, width in widths.items():
        needle = f"cityImage('{base}', "
        start = 0
        while True:
            index = patched.find(needle, start)
            if index < 0:
                break
            head = index + len(needle)
            tail = patched.find(",", head)
            patched = patched[:head] + str(width) + patched[tail:]
            start = head
    if patched != content:
        (ROOT / "src" / "content.ts").write_text(patched, encoding="utf-8", newline="\n")
        print("content.ts 里的图片宽度已更新")

    return 0


if __name__ == "__main__":
    sys.exit(main())
