"""Remakes a scanned map with Gemini as two pictures: a base without names, and a transparent layer of name tags.

Two requests: the scan gives the base, then the scan and the new base together give the tags, so that the tags
are placed on that base. Needs the `google-genai` package and GEMINI_API_KEY, for a project with billing turned
on. Every picture is billed to that account. The rest of Map Builder works without it.
"""
import base64
import io
import math
import re
import shutil

from PIL import Image

from . import library
from . import project as proj

MODEL = 'gemini-nano-banana-3'
SIZE = '2K'
COST = 'about 12 US cents (Rs 11)'      # for one map: two 2K pictures, with what is sent and the thinking
SHAPES = ('1:1', '2:3', '3:2', '3:4', '4:3', '9:16', '16:9', '21:9')
LONG_SIDE = 4096        # pixels of the scan that are sent; small place names must stay readable

BASE_PROMPT = """
Remaster this historical scanned map into a high-resolution, clean physical relief map in a classic 1915 \
cartographic style (parchment-cream borders, shaded topographic relief, soft blue oceans and rivers, subtle \
latitude/longitude graticule lines).

STRICT REQUIREMENTS:
- Remove ALL text, place names, titles, legend text, scale numbers, and coordinate labels completely.
- Keep all geographic features faithful to the original scan: coastlines, rivers, lakes, mountain ranges, \
deserts, and any inset map frames.
- Draw the land anew in the natural colours of shaded relief: green lowlands, tan and brown uplands and desert. Do \
not copy the flat colour wash, the paper or the engraved hachures of the scan.
- Over that relief, keep the kingdoms, provinces and tribes that the scan sets apart by colour, each as a \
see-through tint with its boundary line, and keep every route line and arrow. Same place and shape as in the scan.
- Look for single letters of widely spaced names (such as I S R A E L) and remove every one of them.
- Add nothing: draw no lake, river, island, border or town that is not in the scan. The map shows ancient times, \
so there are no reservoirs behind modern dams (none on the Euphrates or the Tigris) and no canals.
- Leave the title cartouche and border margins completely blank (empty shapes only, no letters or numbers).
- Leave out the scale bar, the page edges and anything that is not the map.
- If the scan has a key that explains its colours or lines, draw it as a plain cream box with only the small colour \
squares or line samples, one under another, and leave the space beside each blank. If it has none, draw none.
- Keep the map the same way up as in the scan.
- Output a flat, clean, print-ready cartographic base layer.
"""

LABELS_PROMPT = """
Using Image 1 (the original scanned map) for historical place names and Image 2 (the text-free base map) for \
exact spatial alignment, create a standalone label overlay layer on a fully transparent background. It will be \
laid over Image 2.

STRICT REQUIREMENTS:
- Draw ONLY name tags. No land, ocean, terrain, shading, map colors, border, neatline, graticule, coordinate \
numbers, scale bar or legend. Everything outside the tags is fully transparent.
- Same size and shape of picture as Image 2. Put every tag at the true position of its place on Image 2.
- Style every name as a clean, legible, solid, opaque cartographic tag with dark text:
  * Cities/Sites: small red pin/dot + cream rounded tag box
  * Regions/Empires: muted gold/tan ribbon banner
  * Seas/Rivers: soft blue rounded tag box
  * Mountains/Peaks: muted green rounded tag box
  * The map's title: one cream rounded tag box, in the empty title cartouche of Image 2 if there is one
- Every tag is one straight, flat box or ribbon. It may be turned to follow a river or a coast, but never bent, \
curved or stepped; a name on two lines is in one plain rectangle.
- A tag must not hide what it names: put the tag of a small island or lake beside it.
- Draw no colour squares or line samples: they are on Image 2 if the map has a key. Put the words of the key beside \
them, one small cream tag for each.
- Every name sits on a tag, river and mountain names too: never bare lettering on the map.
- One name per tag. No tag may touch or overlap another tag: leave a clear gap of bare map between any two. \
Where places are crowded, make the tags smaller and move them outwards, each joined to its pin by a thin line.
- Copy every name from Image 1 in English, with the spelling exactly as printed there.
"""

NAMES_PROMPT = """
The names on the map have been read and checked. Draw a tag for every one of these, once each, and no others:
"""


class RemakeError(Exception):
    """The map could not be remade; the message is written for the person using the app."""


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')[:60].strip('_')


def shape(size):
    """The picture shape Gemini offers that is nearest to (width, height)."""
    def distance(name):
        w, h = map(int, name.split(':'))
        return abs(math.log(size[0] / size[1] * h / w))
    return min(SHAPES, key=distance)


def ask(pictures, prompt, aspect, transparent):
    """One request to Gemini -> the picture it made."""
    try:
        from google import genai
    except ImportError as error:
        raise RemakeError('The "google-genai" package is not installed. Run: pip install -U google-genai') from error
    contents = []
    for picture in pictures:
        data = io.BytesIO()
        picture.convert('RGB').save(data, 'JPEG', quality=92)
        contents.append({'type': 'image', 'mime_type': 'image/jpeg', 'data': base64.b64encode(data.getvalue()).decode()})
    try:
        client = genai.Client(http_options={'api_version': 'v1beta'})
    except ValueError as error:
        raise RemakeError('No Gemini key found. Set GEMINI_API_KEY and start Map Builder again.') from error
    if not hasattr(client, 'interactions'):
        raise RemakeError('The "google-genai" package is too old. Run: pip install -U google-genai')
    try:
        answer = client.interactions.create(
            model=MODEL, input=[*contents, {'type': 'text', 'text': prompt}], store=False, timeout=600,
            response_format={'type': 'image', 'aspect_ratio': aspect, 'image_size': SIZE, 'mime_type': 'image/png',
                             'background': 'transparent' if transparent else 'opaque'})
    except Exception as error:      # the library's own errors differ between versions of google-genai
        code = getattr(error, 'status_code', None)
        if code == 429:
            raise RemakeError('Gemini refused the request because the quota is used up. Making pictures has no free '
                              'quota: turn on billing for this key in Google AI Studio.') from error
        if code:
            raise RemakeError(f'Gemini returned an error ({code}): {error}') from error
        raise RemakeError(f'Could not reach Gemini: {error}') from error
    if answer.output_image and answer.output_image.data:
        return Image.open(io.BytesIO(base64.b64decode(answer.output_image.data)))
    raise RemakeError(f'Gemini sent no picture back ({answer.status}).')


def remake(scan, picture, turn=0, report=lambda text: None):
    """Makes a library map from a scan -> the map's name.

    scan: its entry in scans.json; "names", if it has any, is text that lists the names on the map. picture: its file. turn: degrees to turn the scan anticlockwise first.
    Pictures are paid for, so each is kept in library/.remake/ as soon as it arrives; if the second request
    fails, the next try starts from the base that is already there.
    """
    work = proj.LIBRARY / '.remake' / f'{_slug(scan["id"])}_{turn}'
    work.mkdir(parents=True, exist_ok=True)
    original = Image.open(picture).convert('RGB')
    if turn:
        original = original.rotate(turn, expand=True)
    original.thumbnail((LONG_SIDE, LONG_SIDE))
    aspect = shape(original.size)

    if not (work / 'base.png').exists():
        report('making the base')
        ask([original], BASE_PROMPT, aspect, False).convert('RGB').save(work / 'base.png')
    base = Image.open(work / 'base.png')
    report('making the name tags')
    prompt = LABELS_PROMPT + (NAMES_PROMPT + scan['names'] + '\n' if scan.get('names') else '')
    tags = ask([original, base], prompt, aspect, True).convert('RGBA')
    tags.save(work / 'layer1.png')
    if tags.getchannel('A').getextrema()[0] > 0:
        raise RemakeError(f'Gemini drew the name tags on a solid background. The picture is kept in {work}. '
                          'Trying again makes only the tags again.')
    if tags.size != base.size:
        tags.resize(base.size, Image.Resampling.LANCZOS).save(work / 'layer1.png')

    report('finding the tags')
    first = name = _slug(scan['title']) or _slug(scan['id'].split('/')[-1])
    count = 1
    while (proj.LIBRARY / name).exists():
        count += 1
        name = f'{first}_{count}'
    project = proj.create(proj.LIBRARY / name, work / 'base.png', [work / 'layer1.png'])
    project['about'] = {key: scan[key] for key in library.DETAILS if scan[key]}
    proj.save(proj.LIBRARY / name, project)
    base.close()
    shutil.rmtree(work)
    return name
