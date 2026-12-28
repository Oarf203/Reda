"""Rebuild the four R1 board views from the frozen Gerber, drills and IPC.

Default: compare RGBA pixels in memory. --output takes a new directory.
Geometry is in millimetres with origin at the lower left in the top view.
Only the solder-side picture is mirrored. Colours are illustrative.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from shapely.ops import unary_union

from check_copper import COPPER, ROOT, group_pins, ipc_points, read_data
from plot_reader import capsule, require, union

WIDTH, HEIGHT = 98, 76
SCALE = 27
SUPERSAMPLE = 2


def polygons(shape):
    if shape.geom_type == 'Polygon':
        yield shape
    elif not shape.is_empty:
        for part in shape.geoms:
            yield from polygons(part)


def tint(image, geometry, colour):
    def pixel(ring):
        scale = SCALE * SUPERSAMPLE
        return [(round(x * scale), round((HEIGHT - y) * scale)) for x, y in ring.coords]

    mask = Image.new('L', image.size, 0)
    draw = ImageDraw.Draw(mask)
    for shape in sorted(polygons(geometry), key=lambda p: p.area, reverse=True):
        if shape.area < .00005:
            continue
        draw.polygon(pixel(shape.exterior), fill=255)
        for hole in shape.interiors:
            draw.polygon(pixel(hole), fill=0)
    image.paste(colour, mask=mask)


def render():
    fab = ROOT / 'fab'
    apertures = {}
    layers, plated, vias, bare = read_data(fab / 'MP4-FM-R1-Gerber.zip', apertures=apertures)
    intent = json.loads((ROOT / 'engineering-intent.json').read_bytes())
    points = list(ipc_points((fab / 'MP4-FM-R1.356a').read_text('utf8'), intent))
    surfaces, owners, _ = group_pins(layers, points, plated, vias, apertures)
    # Colour the continuous FM supply plane by its IPC owner, not by position.
    fm = [p for p, net in zip(surfaces['G2'], owners['G2']) if net == 'V30']
    require(fm, 'No V30 on G2')
    fm_plane = max(fm, key=lambda p: p.area)
    via_holes = unary_union([capsule(*d) for d in vias])
    through = unary_union([capsule(*d) for d in plated + bare if d not in vias])
    side = {'GTL': ('GTS', 'GTO'), 'GBL': ('GBS', 'GBO')}
    scale = SCALE * SUPERSAMPLE
    for key in COPPER:
        image = Image.new('RGBA', (WIDTH * scale, HEIGHT * scale), '#09272c')
        copper = union(layers[key])
        if key in side:
            mask, silk = side[key]
            tint(image, copper, '#0d514a')
            tint(image, copper.intersection(union(layers[mask])), '#f3cb75')
            tint(image, union(layers[silk]), '#fcf9ee')
        else:
            tint(image, copper, '#d2834e' if key == 'G1' else '#c48050')
            if key == 'G2':
                tint(image, fm_plane, '#dfa45f')
        tint(image, via_holes, '#102e32')
        tint(image, through, (0, 0, 0, 0))
        if key == 'GBL':
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        yield key, image.resize((WIDTH * SCALE, HEIGHT * SCALE), Image.Resampling.LANCZOS)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Also write PNGs to a new directory')
    output = parser.parse_args().output
    if output:
        output.mkdir()
    mismatches = []
    for key, view in render():
        name = f'PCB-{key}.png'
        if output:
            with (output / name).open('xb') as f:
                view.save(f, format='PNG')
        with Image.open(ROOT / 'docs' / name) as saved:
            same = (saved.mode == view.mode and saved.size == view.size
                    and ImageChops.difference(saved, view).getbbox(alpha_only=False) is None)
        if not same:
            mismatches.append(name)
        print(name, view.size, 'same pixels' if same else 'different pixels')
    if mismatches:
        raise SystemExit('Recheck plot inputs and library versions for ' + ', '.join(mismatches))


if __name__ == '__main__':
    main()
