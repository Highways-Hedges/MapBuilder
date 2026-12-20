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
