import json
import os

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from mapbuilder import project as proj
from mapbuilder import tags

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
FONT = str(proj.FONTS / 'atkinson-bold.ttf')


def layer_with_tags():
    """A 400x300 layer: an upright tag at (120, 80) with a leader line to its right, and a tag turned 30 degrees."""
    image = Image.new('RGBA', (400, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.line([(170, 80), (260, 80)], fill=(20, 40, 60, 255), width=3)
    draw.rounded_rectangle([70, 64, 170, 96], 5, fill=(220, 235, 245, 255), outline=(20, 40, 60, 255), width=2)
    draw.text((120, 80), 'NILE', font=ImageFont.truetype(FONT, 18), fill=(0, 0, 0, 255), anchor='mm')
    tag = Image.new('RGBA', (140, 36), (0, 0, 0, 0))
    d = ImageDraw.Draw(tag)
    d.rounded_rectangle([0, 0, 139, 35], 5, fill=(200, 225, 200, 255), outline=(30, 60, 30, 255), width=2)
    d.text((70, 18), 'ZAGROS', font=ImageFont.truetype(FONT, 18), fill=(0, 0, 0, 255), anchor='mm')
    turned = tag.rotate(-30, expand=True, resample=Image.BICUBIC)
    image.alpha_composite(turned, (250 - turned.width // 2, 200 - turned.height // 2))
    return np.array(image)


def test_finds_upright_and_turned_tags_but_not_lines():
    found = tags.find_tags(layer_with_tags())
    assert len(found) == 2
    upright, turned = found
    assert upright['box'] == pytest.approx([120.5, 80.5, 101, 33], abs=2) and upright['angle'] == 0
    assert turned['box'] == pytest.approx([250, 200, 140, 36], abs=3) and turned['angle'] == pytest.approx(30, abs=1)
    assert upright['anchor'][0] == 1.0                      # held where the leader line meets it
    assert upright['lines'] == 1 and upright['cap'] == pytest.approx(13, abs=2)
    assert upright['cut'][0] < upright['text_span'][0] < upright['text_span'][1] < upright['cut'][1]


def test_erase_removes_the_tag_and_keeps_the_line():
    layer = layer_with_tags()
    tags.erase(layer, tags.find_tags(layer)[0])
    assert layer[60:100, 60:172, 3].max() == 0
    assert layer[80, 200, 3] == 255


def test_stretch_keeps_the_caps_and_sets_the_width():
    layer = layer_with_tags()
    tag = tags.find_tags(layer)[0]
    sprite = tags.tag_sprite(Image.fromarray(layer), tag)
    wide = tags.stretch(sprite, tag['cut'], 300)
    left, right = tags.PAD + tag['cut'][0], sprite.shape[1] - tags.PAD - tag['cut'][1]
    assert wide.shape[1] == left + 300 + right
    assert (wide[:, :left] == sprite[:, :left]).all() and (wide[:, -right:] == sprite[:, -right:]).all()
    middle = wide[tags.PAD + 4:-tags.PAD - 4, left:left + 300]
    assert (middle == middle[:, :1]).all() and middle[..., 3].min() == 255       # one clean column, no old text


def test_wrap_and_translation():
    assert proj.wrap('aa bb cc dd', 2) == 'aa bb\ncc dd'
    assert proj.wrap('one two', 1) == 'one two'
    names = {'river nile': {'ta': 'நைல் நதி'}}
    assert proj.translated(names, {'text': 'RIVER\nNILE'}, 'ta') == ('நைல்\nநதி', True)
    assert proj.translated(names, {'text': 'RIVER\nNILE'}, 'hi') == ('RIVER\nNILE', False)
    assert proj.translated(names, {'text': 'RIVER NILE', 'translate': False}, 'ta') == ('RIVER NILE', True)


def test_draws_a_flat_map_with_the_translated_name(tmp_path, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from mapbuilder.render import Map
    app = QGuiApplication.instance() or QGuiApplication([])
    Image.new('RGB', (400, 300), (240, 230, 200)).save(tmp_path / 'base.png')
    Image.fromarray(layer_with_tags()).save(tmp_path / 'layer.png')
    project = proj.detect(tmp_path, dict(base='base.png', layers=['layer.png'], labels=[]))
    project['labels'][0]['text'] = 'NILE'
    proj.save(tmp_path, project)
    assert proj.load(tmp_path) == json.loads(json.dumps(project))
    monkeypatch.setattr(proj, 'NAMES', tmp_path / 'names.json')
    (tmp_path / 'names.json').write_text(json.dumps({'nile': {'ta': 'நைல் நதி ஆறு'}}), encoding='utf-8')
    the_map = Map(tmp_path)
    assert the_map.missing('ta') == [] and the_map.missing('hi') == ['NILE']
    english, tamil = the_map.draw('en'), the_map.draw('ta')
    assert (tamil.width(), tamil.height()) == (400, 300) and the_map.draw('ta', 2).width() == 800
    paper = english.pixelColor(5, 5)
    # the long Tamil name makes the tag grow to the left, away from the leader line on its right
    assert english.pixelColor(40, 80) == paper and tamil.pixelColor(40, 80) != paper
    assert tamil.pixelColor(200, 80) == english.pixelColor(200, 80) != paper          # the line is still there
    assert tamil.pixelColor(250, 200) == paper                                        # the unnamed tag is removed
    del app


def test_lists_scans_and_keeps_what_was_typed(tmp_path, monkeypatch):
    from mapbuilder import library
    monkeypatch.setattr(proj, 'LIBRARY', tmp_path / 'library')
    maps = tmp_path / 'scans' / 'hurlbut_1910' / 'maps'
    maps.mkdir(parents=True)
    (maps.parent / 'SOURCE.txt').write_text('J. L. Hurlbut, Bible Atlas (1910)\nhttps://example.org\n', encoding='utf-8')
    Image.new('RGB', (900, 600), (200, 180, 150)).save(maps / 'h03 Physical Map of Palestine.jpg')
    Image.new('RGB', (900, 600), (200, 180, 150)).save(maps / 'hurlbut_1910_p012.jpg')
    (maps / 'notes.txt').write_text('not a picture')
    data = library.list_scans(tmp_path / 'scans')
    assert data['atlases'] == {'hurlbut_1910': 'J. L. Hurlbut, Bible Atlas (1910)'}
    assert [(s['id'], s['title']) for s in data['scans']] == [
        ('hurlbut_1910/h03 Physical Map of Palestine', 'Physical Map of Palestine'), ('hurlbut_1910/hurlbut_1910_p012', '')]
    data['scans'][1].update(title='Typed', remade='palestine')
    library.save_scans(data)
    again = library.list_scans(tmp_path / 'scans')
    assert again['scans'][1]['title'] == 'Typed' and again['scans'][1]['remade'] == 'palestine'
    assert library.load_scans() == again and library.scans_root(again) == (tmp_path / 'scans').resolve()
    small = Image.open(library.thumb(maps / 'hurlbut_1910_p012.jpg'))
    assert max(small.size) <= 220


def test_new_map_keeps_its_sources_apart(tmp_path):
    Image.new('RGB', (400, 300), (240, 230, 200)).save(tmp_path / 'b.png')
    Image.fromarray(layer_with_tags()).save(tmp_path / 'l.png')
    project = proj.create(tmp_path / 'library' / 'nile', tmp_path / 'b.png', [tmp_path / 'l.png'])
    assert project['base'] == 'source/base.png' and project['layers'] == ['source/layer1.png']
    assert sorted(f.name for f in (tmp_path / 'library' / 'nile' / 'source').iterdir()) == ['base.png', 'layer1.png']
    assert len(project['labels']) == 2 and proj.load(tmp_path / 'library' / 'nile') == project


def test_remake_keeps_a_paid_base_when_the_tags_fail(tmp_path, monkeypatch):
    from mapbuilder import remake
    monkeypatch.setattr(proj, 'LIBRARY', tmp_path / 'library')
    Image.new('RGB', (600, 900), (200, 180, 150)).save(tmp_path / 'scan.jpg')
    scan = dict(id='atlas/atlas_p001', title='The Nile', region='Egypt', period='', keywords=[], remade='')
    base, tags = Image.new('RGB', (400, 300), (240, 230, 200)), Image.fromarray(layer_with_tags())
    answers, asked = [base, tags.convert('RGB'), tags, base, tags], []

    def ask(pictures, prompt, aspect, transparent):
        asked.append((len(pictures), aspect, transparent))
        return answers.pop(0)
    monkeypatch.setattr(remake, 'ask', ask)
    try:
        remake.remake(scan, tmp_path / 'scan.jpg', -90)
        assert False, 'a solid background must be refused'
    except remake.RemakeError:
        pass
    assert not (tmp_path / 'library' / 'the_nile').exists()
    assert remake.remake(scan, tmp_path / 'scan.jpg', -90) == 'the_nile'
    assert asked == [(1, '3:2', False), (2, '3:2', True), (2, '3:2', True)]     # the base was asked for once
    project = proj.load(tmp_path / 'library' / 'the_nile')
    assert len(project['labels']) == 2 and project['about'] == {'title': 'The Nile', 'region': 'Egypt'}
    assert remake.remake(scan, tmp_path / 'scan.jpg') == 'the_nile_2'
    assert asked[-1][1] == '2:3'


def test_remake_sends_the_names_that_were_read_from_the_scan(tmp_path, monkeypatch):
    from mapbuilder import remake
    monkeypatch.setattr(proj, 'LIBRARY', tmp_path / 'library')
    Image.new('RGB', (400, 300), (240, 230, 200)).save(tmp_path / 'scan.jpg')
    prompts = []

    def ask(pictures, prompt, aspect, transparent):
        prompts.append(prompt)
        return Image.fromarray(layer_with_tags()) if transparent else Image.new('RGB', (400, 300))
    monkeypatch.setattr(remake, 'ask', ask)
    scan = dict(id='a/b', title='The Nile', region='', period='', keywords=[])
    remake.remake(dict(scan, names='Regions: ELAM'), tmp_path / 'scan.jpg')
    remake.remake(scan, tmp_path / 'scan.jpg')
    assert 'ELAM' not in prompts[0] and prompts[1].endswith('Regions: ELAM\n') and prompts[3] == remake.LABELS_PROMPT


def test_remake_request_asks_for_a_transparent_background(monkeypatch):
    """What goes over the wire, with a stand-in for Gemini's server."""
    import base64, io, json, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import pytest
    pytest.importorskip('google.genai')
    from mapbuilder import remake
    seen, png = [], io.BytesIO()
    Image.new('RGBA', (30, 20), (1, 2, 3, 0)).save(png, 'PNG')

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            picture = dict(type='image', mime_type='image/png', data=base64.b64encode(png.getvalue()).decode())
            answer = json.dumps(dict(id='1', object='interaction', status='completed', model=remake.MODEL,
                                     steps=[dict(type='model_output', content=[picture])])).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass
    server = HTTPServer(('127.0.0.1', 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv('GOOGLE_GEMINI_BASE_URL', f'http://127.0.0.1:{server.server_port}')
    monkeypatch.delenv('GOOGLE_API_KEY', raising=False)
    monkeypatch.setenv('GEMINI_API_KEY', 'stand-in')
    try:
        picture = remake.ask([Image.new('RGB', (60, 40))], 'tags', '3:2', True)
    finally:
        server.shutdown()
        server.server_close()
    assert picture.mode == 'RGBA' and picture.size == (30, 20)
    path, body = seen[0]
    assert path.endswith('/v1beta/interactions') and body['model'] == remake.MODEL and body['store'] is False
    assert [part['type'] for part in body['input'][0]['content']] == ['image', 'text']
    assert body['response_format'] == {'type': 'image', 'aspect_ratio': '3:2', 'image_size': '2K', 'mime_type': 'image/png',
                                       'background': 'transparent'}


def stepped_tag_and_pins():
    """A two-line tag that is wide above and narrow below, and a tag with a red pin touching its right side."""
    image = Image.new('RGBA', (500, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(FONT, 26)
    draw.rounded_rectangle([60, 40, 380, 84], 8, fill=(170, 205, 235, 255))
    draw.rounded_rectangle([160, 70, 280, 120], 8, fill=(170, 205, 235, 255))
    draw.text((220, 62), 'MEDITERRANEAN', font=font, fill=(20, 40, 80, 255), anchor='mm')
    draw.text((220, 98), 'SEA', font=font, fill=(20, 40, 80, 255), anchor='mm')
    draw.rounded_rectangle([200, 200, 290, 236], 6, fill=(245, 238, 220, 255))
    draw.text((242, 218), 'Tyre', font=font, fill=(40, 30, 20, 255), anchor='mm')
    draw.ellipse([284, 208, 304, 228], fill=(200, 35, 40, 255))
    return np.array(image)


def test_a_ribbon_is_cut_beside_its_name_not_in_its_tails():
    image = Image.new('RGBA', (400, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for tail in ([(40, 45), (110, 45), (110, 85), (40, 85), (55, 65)], [(360, 45), (290, 45), (290, 85), (360, 85), (345, 65)]):
        draw.polygon(tail, fill=(190, 160, 105, 255), outline=(120, 90, 50, 255))
    draw.rectangle([90, 35, 310, 75], fill=(215, 185, 130, 255), outline=(120, 90, 50, 255), width=2)
    draw.text((200, 55), 'EGYPT', font=ImageFont.truetype(FONT, 26), fill=(20, 15, 10, 255), anchor='mm')
    ribbon, = tags.find_tags(np.array(image))
    left = ribbon['box'][0] - ribbon['box'][2] / 2 + ribbon['cut'][0]
    right = ribbon['box'][0] - ribbon['box'][2] / 2 + ribbon['cut'][1]
    assert 90 < left < 100 and 300 < right < 311


def test_a_tag_that_stands_on_end_is_read_upwards():
    tag = Image.new('RGBA', (160, 36), (200, 220, 240, 255))
    ImageDraw.Draw(tag).text((80, 18), 'Jordan', font=ImageFont.truetype(FONT, 18), fill=(0, 0, 0, 255), anchor='mm')
    layer = Image.new('RGBA', (200, 300), (0, 0, 0, 0))
    layer.paste(tag.rotate(90, expand=True), (80, 60))
    jordan, = tags.find_tags(np.array(layer))
    assert jordan['angle'] == -90 and jordan['box'][2:] == [160, 36] and jordan['lines'] == 1


def test_a_stepped_tag_is_redrawn_as_a_plate_and_pins_are_not_tags():
    sea, tyre = tags.find_tags(stepped_tag_and_pins())
    assert 'cut' not in sea and sea['fill'] == '#aacdeb' and sea['cap'] == pytest.approx(18, abs=3)
    assert tyre['box'][0] + tyre['box'][2] / 2 <= 292 and tyre['anchor'][0] > 0.9 and 'cut' in tyre


def test_export_leaves_no_old_letters_and_keeps_the_pin(tmp_path):
    from PySide6.QtGui import QGuiApplication
    from mapbuilder.render import Map
    app = QGuiApplication.instance() or QGuiApplication([])
    Image.new('RGB', (500, 300), (240, 230, 200)).save(tmp_path / 'base.png')
    Image.fromarray(stepped_tag_and_pins()).save(tmp_path / 'layer.png')
    project = proj.detect(tmp_path, dict(base='base.png', layers=['layer.png'], labels=[]))
    for label, text in zip(project['labels'], ('I\nI', 'I')):
        label['text'] = text
    picture = Map(tmp_path, project=project, names={}).draw('en')
    paper = picture.pixelColor(5, 5)
    assert all(picture.pixelColor(x, y) == paper for x in range(60, 150, 3) for y in range(40, 84, 3))
    assert picture.pixelColor(294, 218).name() == '#c82328'
    del app


def test_draws_a_scale_bar_as_long_as_the_distance_it_names(tmp_path, monkeypatch):
    from PySide6.QtGui import QGuiApplication
    from mapbuilder.render import Map
    app = QGuiApplication.instance() or QGuiApplication([])
    Image.new('RGB', (1000, 600), (120, 160, 120)).save(tmp_path / 'base.png')
    scale = dict(left=100, top=400, length=50, unit='miles', per_unit=6)
    proj.save(tmp_path, dict(base='base.png', layers=[], scale=scale, labels=[]))
    monkeypatch.setattr(proj, 'NAMES', tmp_path / 'names.json')
    (tmp_path / 'names.json').write_text(json.dumps({'miles': {'ta': 'மைல்'}}), encoding='utf-8')
    the_map = Map(tmp_path)
    assert the_map.missing('en') == [] and the_map.missing('ta') == ['km']
    image = the_map.draw('en')
    bar = [x for x in range(105, 425) if image.pixelColor(x, 427).name() in ('#3c3832', '#ffffff')]
    assert bar[0] == pytest.approx(115, abs=2) and bar[-1] == pytest.approx(415, abs=2)       # 50 miles x 6 pixels
    assert all(image.pixelColor(x, y).green() == 160 for x in range(0, 1000, 3) for y in range(0, 395, 3))
    assert min(image.pixelColor(x, y).lightness() for x in range(200, 330) for y in range(406, 420)) < 80   # its text
    del app
