"""Regenerate the Windows icon and transparent mark from the shared artwork."""

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QIODevice

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ethanai.appearance import brand_image, line_image

ASSETS = Path(__file__).resolve().parents[1] / "ethanai" / "assets"


def png(size, tiled=False):
    data = QByteArray()
    sink = QBuffer(data)
    sink.open(QIODevice.OpenModeFlag.WriteOnly)
    if not brand_image(size, tiled=tiled).save(sink, "PNG"):
        raise RuntimeError("Could not encode the EthanAI artwork.")
    return bytes(data)


def main():
    (ASSETS / "ethanai.png").write_bytes(png(256))
    for theme, ink in {"light": "#525f74", "dark": "#a2acbc"}.items():
        for symbol in ("chevron", "close"):
            line_image(symbol, ink).save(str(ASSETS / f"{symbol}-{theme}.png"))
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images = [png(size, tiled=True) for size in sizes]
    index = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    offset = len(index) + 16 * len(sizes)
    for size, image in zip(sizes, images):
        index.extend(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset))
        offset += len(image)
    (ASSETS / "ethanai.ico").write_bytes(index + b"".join(images))


if __name__ == "__main__":
    main()
