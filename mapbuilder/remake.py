"""Remakes a scanned map with Gemini as two pictures: a base without names, and a transparent layer of name tags.

Two requests: the scan gives the base, then the scan and the new base together give the tags, so that the tags
are placed on that base. Needs the `google-genai` package and GEMINI_API_KEY, for a project with billing turned
on. Every picture is billed to that account. The rest of Map Builder works without it.
"""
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
- Leave the title cartouche and border margins completely blank (empty shapes only, no letters or numbers).
- Leave out the scale bar, the legend, the page edges and anything that is not the map.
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
- One name per tag. Tags must not touch or cover one another; where places are crowded, move the tag aside and \
join it to its pin with a thin line.
- Copy every name from Image 1 in English, with the spelling exactly as printed there.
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
        from google.genai import errors, types
    except ImportError as error:
        raise RemakeError('The "google-genai" package is not installed. Run: pip install google-genai') from error
    contents = []
    for picture in pictures:
        data = io.BytesIO()
        picture.convert('RGB').save(data, 'JPEG', quality=92)
        contents.append(types.Part.from_bytes(data=data.getvalue(), mime_type='image/jpeg'))
    # the google-genai package has no field for the background yet, so it is added to the request as it is sent
    background = {'generationConfig': {'imageConfig': {'background': 'transparent' if transparent else 'opaque'}}}
    try:
        client = genai.Client()
    except ValueError as error:
        raise RemakeError('No Gemini key found. Set GEMINI_API_KEY and start Map Builder again.') from error
    try:
        response = client.models.generate_content(
            model=MODEL, contents=[*contents, prompt],
            config=types.GenerateContentConfig(
                response_modalities=['IMAGE'],
                image_config=types.ImageConfig(aspect_ratio=aspect, image_size=SIZE),
                http_options=types.HttpOptions(timeout=600_000, extra_body=background)))
    except errors.APIError as error:
        if error.code == 429:
            raise RemakeError('Gemini refused the request because the quota is used up. Making pictures has no free '
                              'quota: turn on billing for this key in Google AI Studio.') from error
        raise RemakeError(f'Gemini returned an error ({error.code}): {error.message}') from error
    except Exception as error:      # the network library's own errors differ between versions of google-genai
        raise RemakeError(f'Could not reach Gemini: {error}') from error
    for part in response.parts or []:
        if part.inline_data and not part.thought:
            return Image.open(io.BytesIO(part.inline_data.data))
    reason = response.candidates[0].finish_reason if response.candidates else response.prompt_feedback
    raise RemakeError(f'Gemini sent no picture back ({reason}).')


def remake(scan, picture, turn=0, report=lambda text: None):
    """Makes a library map from a scan -> the map's name.

    scan: its entry in scans.json. picture: its file. turn: degrees to turn the scan anticlockwise first.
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
    tags = ask([original, base], LABELS_PROMPT, aspect, True).convert('RGBA')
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
