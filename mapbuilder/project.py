"""A map in the library: a folder with source/ (the original pictures, never changed), project.json, and
out/ (the exported maps).

project.json:
  about    catalogue details: title, region, period, keywords
  base     the picture under everything (no names on it)
  layers   transparent pictures drawn over it, in order; each holds tags
  erase    [x0, y0, x1, y1] areas made transparent in every layer (a watermark)
  patch    [x0, y0, x1, y1] areas of the base painted over with the colour around them
  scale    an optional scale bar: left, top (pixels, the corner of its plate), length (in units),
           unit ("miles" or "feet") and per_unit (pixels in one unit)
  labels   one per name on the map:
    layer    index into layers
    text     the English name; "\\n" starts a new line
    box      [centre x, centre y, width, height] of the original tag; angle: its turn, clockwise degrees
    anchor   the point of the tag that stays in place when its width changes, as [0-1, 0-1] of the box
    cut, text_span, rows, lines, cap, ink   how the tag's artwork is cut up (see tags.py)
    fill, ink  in place of those, for a tag that cannot be cut up: it is redrawn as a plain plate,
               just high enough for its text if it also has cap (the height of its letters)
    drop       true: remove the tag and draw nothing
    translate  false: the same text in every language
    plain      true: text added by hand, of `cap` height, centred in the box; nothing is removed

names.json, beside the projects, holds the translations: {"english name": {"ta": "...", ...}}.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import tags

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / 'fonts'
NAMES = ROOT / 'names.json'
LIBRARY = ROOT / 'library'
# code: (language, font file)
LANGS = {
    'en': ('English', 'atkinson-bold.ttf'),
    'ta': ('Tamil', 'mukta-malar.ttf'),
    'hi': ('Hindi', 'mukta.ttf'),
    'te': ('Telugu', 'mandali.ttf'),
    'kn': ('Kannada', 'anek-kannada.ttf'),
    'ml': ('Malayalam', 'manjari.ttf'),
    'mr': ('Marathi', 'mukta.ttf'),
    'gu': ('Gujarati', 'mukta-vaani.ttf'),
    'bn': ('Bengali', 'hind-siliguri.ttf'),
    'pa': ('Punjabi', 'mukta-mahee.ttf'),
    'or': ('Odia', 'anek-odia.ttf'),
    'as': ('Assamese', 'hind-siliguri.ttf'),
    'ur': ('Urdu', 'noto-naskh-arabic.ttf'),
}


def load(folder):
    return json.loads((Path(folder) / 'project.json').read_text(encoding='utf-8'))


def save(folder, project):
    head = {k: v for k, v in project.items() if k != 'labels'}
    lines = ',\n'.join('    ' + json.dumps(label, ensure_ascii=False) for label in project['labels'])
    text = json.dumps(head, ensure_ascii=False, indent=2)[:-2] + ',\n  "labels": [\n' + lines + '\n  ]\n}\n'
    (Path(folder) / 'project.json').write_text(text, encoding='utf-8', newline='\n')


def open_layer(folder, name):
    return np.array(Image.open(Path(folder) / name).convert('RGBA'))


def detect(folder, project):
    """Finds the tags in every layer. A tag found before (same layer, same place) keeps what was typed for it;
    labels marked plain are kept as they are."""
    typed = ('text', 'drop', 'translate', 'anchor_set')
    old = project.get('labels', [])
    labels = [label for label in old if label.get('plain')]
    for index, name in enumerate(project['layers']):
        for tag in tags.find_tags(open_layer(folder, name)):
            if any(x0 <= tag['box'][0] < x1 and y0 <= tag['box'][1] < y1 for x0, y0, x1, y1 in project.get('erase', [])):
                continue
            label = dict(layer=index, text='', **tag)
            for before in old:
                if before['layer'] == index and not before.get('plain') and \
                        abs(before['box'][0] - tag['box'][0]) < 6 and abs(before['box'][1] - tag['box'][1]) < 6:
                    label.update({k: before[k] for k in typed if k in before})
                    if before.get('anchor_set'):
                        label['anchor'] = before['anchor']
            labels.append(label)
    project['labels'] = labels
    return project


def key(text):
    return ' '.join(text.split()).casefold()


def load_names():
    return json.loads(NAMES.read_text(encoding='utf-8')) if NAMES.exists() else {}


def save_names(names):
    text = '{\n' + ',\n'.join(f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}'
                              for k, v in sorted(names.items())) + '\n}\n'
    NAMES.write_text(text, encoding='utf-8', newline='\n')


def create(folder, base, layers):
    """Makes a new project folder from a base picture and layer pictures (copied in) and finds the tags."""
    import shutil
    folder = Path(folder)
    (folder / 'source').mkdir(parents=True)
    files = []
    for n, source in enumerate([base, *layers]):
        name = 'source/' + ('base' if n == 0 else f'layer{n}') + Path(source).suffix.lower()
        shutil.copyfile(source, folder / name)
        files.append(name)
    project = detect(folder, dict(about={}, base=files[0], layers=files[1:], erase=[], patch=[], labels=[]))
    save(folder, project)
    return project


def translated(names, label, lang):
    """The label's text in a language -> (text, found). English and untranslated labels are always found."""
    text = label['text']
    if lang == 'en' or label.get('translate') is False:
        return text, True
    other = names.get(key(text), {}).get(lang)
    if not other:
        return text, False
    return wrap(other, text.count('\n') + 1), True


def wrap(text, lines):
    """Breaks text at spaces into at most `lines` lines of about equal length. Text with its own breaks is kept."""
    words = text.split(' ')
    if '\n' in text or lines < 2 or len(words) < 2:
        return text
    if lines > 2:
        lines = 2
    best = min(range(1, len(words)), key=lambda i: max(len(' '.join(words[:i])), len(' '.join(words[i:]))))
    return ' '.join(words[:best]) + '\n' + ' '.join(words[best:])
