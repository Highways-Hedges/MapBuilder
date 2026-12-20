"""The library: the maps made here, and a list of the scanned atlas maps they are remade from.

library/<map>/           one folder per map (see project.py)
library/scans.json       the list of scanned maps. The scans stay where they are; this only describes them:
  root     the folder that holds them, one sub-folder per atlas with a maps/ folder and SOURCE.txt in it
  atlases  {atlas folder: its title, the first line of its SOURCE.txt}
  scans    one per picture: id, atlas, file (under root), title, region, period, keywords,
           remade (the library map made from it, or "")
library/.thumbs/         small copies of the pictures, made when first shown
"""
import hashlib
import json
import os
import re
from pathlib import Path

from PIL import Image

from . import project as proj

Image.MAX_IMAGE_PIXELS = None       # atlas scans are large
PICTURES = ('.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff')
DETAILS = ('title', 'region', 'period', 'keywords')


def scans_file():
    return proj.LIBRARY / 'scans.json'


def maps():
    """The maps in the library -> [(name, folder)]."""
    if not proj.LIBRARY.exists():
        return []
    return [(f.name, f) for f in sorted(proj.LIBRARY.iterdir()) if (f / 'project.json').exists()]


def load_scans():
    if not scans_file().exists():
        return dict(root='', atlases={}, scans=[])
    return json.loads(scans_file().read_text(encoding='utf-8'))


def save_scans(data):
    head = json.dumps({k: v for k, v in data.items() if k != 'scans'}, ensure_ascii=False, indent=2)[:-2]
    rows = ',\n'.join('    ' + json.dumps(scan, ensure_ascii=False) for scan in data['scans'])
    proj.LIBRARY.mkdir(exist_ok=True)
    scans_file().write_text(head + ',\n  "scans": [\n' + rows + '\n  ]\n}\n', encoding='utf-8', newline='\n')


def scans_root(data):
    return (proj.LIBRARY / data['root']).resolve()


def _title_from_name(stem, atlas):
    """A scan named after its map ("h03 Physical Map of Palestine") gives its title; a page number does not."""
    if stem.startswith(atlas):
        return ''
    return re.sub(r'^(\[[^\]]*\]|[a-z]\d+[a-z]?(\+[a-z]?\d+[a-z]?)*)\s+', '', stem).strip()


def list_scans(root):
    """Lists every picture in <root>/<atlas>/maps. What was typed or found before for a scan is kept."""
    root = Path(root).resolve()
    old = {scan['id']: scan for scan in load_scans()['scans']}
    data = dict(root=Path(os.path.relpath(root, proj.LIBRARY)).as_posix(), atlases={}, scans=[])
    for atlas in sorted(f for f in root.iterdir() if (f / 'maps').is_dir()):
        source = atlas / 'SOURCE.txt'
        data['atlases'][atlas.name] = source.read_text(encoding='utf-8').splitlines()[0] if source.exists() else atlas.name
        for file in sorted(f for f in (atlas / 'maps').iterdir() if f.suffix.lower() in PICTURES):
            scan_id = f'{atlas.name}/{file.stem}'
            scan = dict(id=scan_id, atlas=atlas.name, file=file.relative_to(root).as_posix(),
                        title=_title_from_name(file.stem, atlas.name), region='', period='', keywords=[], remade='')
            scan.update({k: v for k, v in old.get(scan_id, {}).items() if k in (*DETAILS, 'remade') and v})
            data['scans'].append(scan)
    save_scans(data)
    return data


def thumb(picture, size=220):
    """A small JPEG copy of a picture, kept in library/.thumbs -> its path."""
    picture = Path(picture)
    stamp = f'{picture.resolve()}|{picture.stat().st_mtime_ns}|{size}'
    file = proj.LIBRARY / '.thumbs' / (hashlib.sha1(stamp.encode()).hexdigest()[:20] + '.jpg')
    if not file.exists():
        file.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(picture) as image:
            image.draft('RGB', (size, size))          # lets a JPEG decode small, which is much quicker
            image.thumbnail((size, size))
            image.convert('RGB').save(file, quality=80)
    return file


def flat(folder, project, size=1568):
    """A map's base and layers as one small picture, as they came (English, nothing redrawn)."""
    image = Image.open(Path(folder) / project['base']).convert('RGBA')
    for name in project['layers']:
        image.alpha_composite(Image.open(Path(folder) / name).convert('RGBA'))
    image.thumbnail((size, size))
    return image.convert('RGB')
