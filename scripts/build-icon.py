"""Rebuild shell/icons/icon.ico from the SVG sources.

16-24 px use shell/icons/icon-small.svg (thicker trace, no drill holes); 32 px and up use ui/icon.svg.
Needs an ffmpeg build with librsvg (set REDA_FFMPEG to its path if it is not on PATH) and Pillow.
"""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SMALL, LARGE = (16, 20, 24), (32, 40, 48, 64, 128, 256)


def render(ffmpeg, svg, size, folder):
    out = Path(folder)/f'{svg.stem}-{size}.png'
    subprocess.run([ffmpeg, '-v', 'error', '-y', '-width', str(size), '-height', str(size), '-i', str(svg), str(out)],
                   check=True)
    with Image.open(out) as image:
        image = image.convert('RGBA')
    if image.size != (size, size):
        raise SystemExit(f'{svg.name} rendered at {image.size}, expected {size}')
    return image


def main():
    ffmpeg = os.environ.get('REDA_FFMPEG') or shutil.which('ffmpeg')
    if not ffmpeg:
        raise SystemExit('ffmpeg not found; set REDA_FFMPEG')
    with TemporaryDirectory() as folder:
        images = [render(ffmpeg, ROOT/'shell/icons/icon-small.svg', s, folder) for s in SMALL]
        images += [render(ffmpeg, ROOT/'ui/icon.svg', s, folder) for s in LARGE]
    largest = images[-1]
    buffer = io.BytesIO()
    largest.save(buffer, format='ICO', sizes=[i.size for i in images], append_images=images[:-1])
    target = ROOT/'shell/icons/icon.ico'
    target.write_bytes(buffer.getvalue())
    with Image.open(target) as check:
        sizes = sorted(check.info['sizes'])
    print(target, len(buffer.getvalue()), 'bytes', sizes)


if __name__ == '__main__':
    sys.exit(main())
