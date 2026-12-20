"""Map Builder.

  python -m mapbuilder [project folder]
      Opens the window.

  python -m mapbuilder scans <folder of scanned atlases>
      Lists the pictures in <folder>/<atlas>/maps in library/scans.json, for the window's "Scanned maps" page.

  python -m mapbuilder detect <project folder>
      Finds the tags in the project's layers and writes them to project.json (names typed before are kept).
      Also writes tags.png: every tag with its number, to see which label is which.

  python -m mapbuilder export <project folder> [--lang ta hi ...] [--layers 1 3 ...] [--scale 2] [--out folder]
      Writes one flat PNG per language (all languages if none are given) and lists the names
      that have no translation yet; those are drawn in English.
      --layers picks the layers to draw, counted from 1 (all if not given); the file name then ends in them.
"""
import argparse
import os
import sys
from pathlib import Path

from . import project as proj


def detect(folder):
    from PIL import Image, ImageDraw
    from . import tags
    project = proj.detect(folder, proj.load(folder))
    proj.save(folder, project)
    layers = [Image.open(Path(folder) / name).convert('RGBA') for name in project['layers']]
    width, x, y, row, places = 1600, 0, 0, 0, []
    found = [(n, label) for n, label in enumerate(project['labels']) if not label.get('plain')]
    sprites = [Image.fromarray(tags.tag_sprite(layers[label['layer']], label)) for _, label in found]
    for sprite in sprites:
        if x + sprite.width + 40 > width:
            x, y, row = 0, y + row + 4, 0
        places.append((x, y))
        x, row = x + sprite.width + 40, max(row, sprite.height)
    sheet = Image.new('RGB', (width, y + row + 4), (90, 90, 90))
    draw = ImageDraw.Draw(sheet)
    for (n, label), sprite, (x, y) in zip(found, sprites, places):
        sheet.paste(sprite, (x + 30, y), sprite)
        draw.text((x + 2, y + 2), str(n), fill=(255, 255, 0) if 'cut' in label else (255, 80, 80))
    sheet.save(Path(folder) / 'tags.png')
    unreadable = [n for n, label in found if 'cut' not in label]
    print(f'{len(found)} tags in {len(layers)} layers; see tags.png. No text found in: {unreadable or "none"}')


def export(folder, langs, scale, out, layers=None):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtGui import QGuiApplication
    from .render import Map
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    the_map = Map(folder, layers and [n - 1 for n in layers])
    for file, missing in the_map.save(out or Path(folder) / 'out', langs or proj.LANGS, scale):
        print(f'{file}' + (f'   {len(missing)} names not translated: {", ".join(missing)}' if missing else ''))
    del app


def main():
    parser = argparse.ArgumentParser(prog='mapbuilder', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command')
    commands.add_parser('detect').add_argument('folder')
    commands.add_parser('scans').add_argument('folder')
    e = commands.add_parser('export')
    e.add_argument('folder')
    e.add_argument('--lang', nargs='*', choices=list(proj.LANGS))
    e.add_argument('--layers', nargs='*', type=int)
    e.add_argument('--scale', type=float, default=1)
    e.add_argument('--out')
    first = sys.argv[1:2]
    if not first or first[0] not in ('detect', 'export', 'scans', '-h', '--help'):
        from .window import run
        return run(first[0] if first else None)
    a = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    if a.command == 'detect':
        detect(a.folder)
    elif a.command == 'scans':
        from . import library
        print(len(library.list_scans(a.folder)['scans']), 'scanned maps listed in', library.scans_file())
    else:
        export(a.folder, a.lang, a.scale, a.out, a.layers)


if __name__ == '__main__':
    main()
