"""Draws a project as one flat picture in one language.

Qt draws the text, because it shapes Indian and Arabic scripts correctly on every system.
"""
import math
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPainter, QPen

from . import project as proj
from . import tags

LATIN_EM = 0.70        # height of a capital letter as a share of the font size
OTHER_SCRIPT = 1.1     # other scripts are set this much larger than Latin capitals to read as the same size
SIZE = {'ta': 0.85}   # languages set smaller than the rest
MAX_GROW = 1.25        # a tag may get this much wider before its text is made smaller ...
MIN_SHRINK = 0.8       # ... down to this share of its size
METRIC = {'miles': (1.609344, 'km'), 'feet': (0.3048, 'm')}
_families = {}


def family(lang):
    file = proj.LANGS[lang][1]
    if file not in _families:
        font_id = QFontDatabase.addApplicationFont(str(proj.FONTS / file))
        if font_id < 0:
            raise OSError(f'cannot load font {file}')
        _families[file] = QFontDatabase.applicationFontFamilies(font_id)[0]
    return _families[file]


def _qimage(rgba):
    rgba = np.ascontiguousarray(rgba)
    h, w = rgba.shape[:2]
    return QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()


def _font(lang, px):
    font = QFont(family(lang))
    font.setPixelSize(max(1, round(px)))
    return font


def _ink(font, line):
    return QFontMetricsF(font).tightBoundingRect(line)


def _text_size(lang, lines, px):
    font = _font(lang, px)
    return (max(QFontMetricsF(font).horizontalAdvance(line) for line in lines),
            max(_ink(font, line).height() for line in lines))


def _fit(lang, lines, px, width, slot):
    """Font size, at most px, at which every line is no higher than `slot` and, if it can be, no wider than `width`."""
    floor = px * MIN_SHRINK
    while px > 6:
        w, h = _text_size(lang, lines, px)
        if h <= slot and (w <= width or px <= floor):
            break
        px -= 0.5
    return px


def _start_size(lang, text, cap):
    px = cap / LATIN_EM * SIZE.get(lang, 1)
    return px if text.isascii() else px * OTHER_SCRIPT


def _draw_lines(painter, lang, lines, px, ink, centre_x, top, height):
    """Draws the lines centred on centre_x, each with its ink centred in an equal share of `height`."""
    font = _font(lang, px)
    painter.setFont(font)
    painter.setPen(QColor(ink))
    slot = height / len(lines)
    for i, line in enumerate(lines):
        box = _ink(font, line)
        painter.drawText(QPointF(centre_x - box.width() / 2 - box.left(),
                                 top + slot * (i + 0.5) - box.height() / 2 - box.top()), line)


def scale_box(scale, width):
    """[x, y, w, h] of the scale bar's plate on a picture `width` pixels wide."""
    u = width / 100
    return [scale['left'], scale['top'], scale['length'] * scale['per_unit'] + 3 * u, 5.4 * u]


def _round_metric(value):
    return f'{value:.1f}'.rstrip('0').rstrip('.') if value < 10 else str(round(value))


class Map:
    """A project opened for drawing. The layers are prepared once; draw() is then quick for each language."""

    def __init__(self, folder, layers=None, project=None, names=None):
        """layers: the indexes of the layers to draw; all of them if not given.
        project, names: used in place of the files, by the window, which changes them as you type."""
        self.folder = Path(folder)
        self.project = proj.load(folder) if project is None else project
        self.shown = set(range(len(self.project['layers'])) if layers is None else layers)
        self.names = proj.load_names() if names is None else names
        base = proj.open_layer(folder, self.project['base'])
        for x0, y0, x1, y1 in self.project.get('patch', []):
            ring = np.concatenate([base[y0 - 4:y0, x0:x1].reshape(-1, 4), base[y1:y1 + 4, x0:x1].reshape(-1, 4),
                                   base[y0:y1, x0 - 4:x0].reshape(-1, 4), base[y0:y1, x1:x1 + 4].reshape(-1, 4)])
            base[y0:y1, x0:x1] = np.median(ring, axis=0)
        self.size = base.shape[1], base.shape[0]
        self.base = _qimage(base)
        self.layers, self.pins, self.sprites = [], [], {}
        for index, name in enumerate(self.project['layers']):
            layer = proj.open_layer(folder, name)
            pin = tags.pins(layer)[..., None]           # drawn last, so that no tag covers one
            pins = np.where(pin, layer, 0).astype(np.uint8)
            layer = np.where(pin, 0, layer).astype(np.uint8)
            mine = [(n, label) for n, label in enumerate(self.project['labels']) if label['layer'] == index]
            if any('cut' in label and not label.get('drop') for _, label in mine):
                whole = tags.Image.fromarray(layer)
                for n, label in mine:
                    if 'cut' in label and not label.get('drop'):
                        self.sprites[n] = tags.tag_sprite(whole, label)
            for _, label in mine:
                if not label.get('plain'):
                    tags.erase(layer, label)
            for x0, y0, x1, y1 in self.project.get('erase', []):
                layer[y0:y1, x0:x1] = pins[y0:y1, x0:x1] = 0
            self.pins.append(_qimage(pins))
            self.layers.append(_qimage(layer))

    def missing(self, lang):
        """English names with no translation in this language."""
        return sorted({label['text'] for label in self.project['labels'] if label.get('text')
                       and label['layer'] in self.shown
                       and not label.get('drop') and not proj.translated(self.names, label, lang)[1]}
                      | {unit for unit in self._units() if not proj.translated(self.names, {'text': unit}, lang)[1]})

    def _units(self):
        scale = self.project.get('scale')
        return [scale['unit'], METRIC[scale['unit']][1]] if scale else []

    def draw(self, lang, scale=1):
        image = QImage(round(self.size[0] * scale), round(self.size[1] * scale), QImage.Format.Format_RGB32)
        painter = QPainter(image)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        painter.scale(scale, scale)
        painter.drawImage(0, 0, self.base)
        for index, layer in enumerate(self.layers):
            if index not in self.shown:
                continue
            painter.drawImage(0, 0, layer)
            for n, label in enumerate(self.project['labels']):
                if label['layer'] == index and label.get('text') and not label.get('drop'):
                    text = proj.translated(self.names, label, lang)[0]
                    if n in self.sprites:
                        self._draw_tag(painter, label, self.sprites[n], lang, text)
                    else:
                        self._draw_plain(painter, label, lang, text)
            painter.drawImage(0, 0, self.pins[index])
        if self.project.get('scale'):
            self._draw_scale(painter, lang)
        painter.end()
        return image

    def save(self, out, langs, scale=1):
        """Writes one PNG per language into `out` -> [(file, names not translated)]."""
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        some = len(self.shown) < len(self.layers)
        suffix = '_layers' + ''.join(str(n + 1) for n in sorted(self.shown)) if some else ''
        done = []
        for lang in langs:
            file = out / f'{self.folder.resolve().name}_{lang}{suffix}.png'
            if not self.draw(lang, scale).save(str(file)):
                raise OSError(f'cannot write {file}')
            done.append((file, self.missing(lang)))
        return done

    def _draw_scale(self, painter, lang):
        """A bar in four parts: the length in miles or feet above it, the same length in metric below."""
        scale, u = self.project['scale'], self.size[0] / 100
        x, y, w, h = scale_box(scale, self.size[0])
        factor, metric = METRIC[scale['unit']]
        painter.setPen(QPen(QColor('#3c3832'), u * 0.1))
        painter.setBrush(QColor('#f8eed8'))
        painter.drawRoundedRect(QRectF(x, y, w, h), u * 0.4, u * 0.4)
        bar = scale['length'] * scale['per_unit']
        for part in range(4):
            painter.setBrush(QColor('#3c3832' if part % 2 == 0 else '#ffffff'))
            painter.drawRect(QRectF(x + 1.5 * u + bar * part / 4, y + 2.4 * u, bar / 4, 0.6 * u))
        for number, unit, top in ((f"{scale['length']:g}", scale['unit'], 0.5 * u),
                                  (_round_metric(scale['length'] * factor), metric, 3.3 * u)):
            word = proj.translated(self.names, {'text': unit}, lang)[0]
            if word == 'miles' and scale['length'] <= 1:
                word = 'mile'                             # English only: "1 mile", "0.5 mile"
            line = f"{number} {word}"
            px = _fit(lang, [line], 1.7 * u * SIZE.get(lang, 1), w - u, 1.6 * u)
            _draw_lines(painter, lang, [line], px, '#1c1c20', x + w / 2, y + top, 1.6 * u)

    def _draw_tag(self, painter, label, sprite, lang, text):
        cx, cy, w, h = label['box']
        cut, span, (top, bottom) = label['cut'], label['text_span'], label['rows']
        lines = text.split('\n')
        pad_l, pad_r = span[0] - cut[0], cut[1] - span[1]
        caps = w - (cut[1] - cut[0])
        slot = (bottom - top) * (1 - 2 * tags.BAND) / len(lines)
        px = _fit(lang, lines, _start_size(lang, text, label['cap']), w * MAX_GROW - caps - pad_l - pad_r, slot)
        text_w = _text_size(lang, lines, px)[0]
        middle = math.ceil(pad_l + text_w + pad_r)
        new_w = caps + middle
        art = _qimage(tags.stretch(sprite, cut, middle))
        au, av = label['anchor']
        c, s = math.cos(math.radians(label['angle'])), math.sin(math.radians(label['angle']))
        dx = (au - 0.5) * (w - new_w)                     # keep the anchor point where it was
        ncx, ncy = cx + dx * c, cy + dx * s
        reach = (abs(c) * new_w + abs(s) * h) / 2         # keep the tag inside the picture
        ncx = min(max(ncx, reach + 2), self.size[0] - reach - 2)
        painter.save()
        painter.translate(ncx, ncy)
        painter.rotate(label['angle'])
        painter.drawImage(QPointF(-new_w / 2 - tags.PAD, -h / 2 - tags.PAD), art)
        text_top = -h / 2 + top + (bottom - top) * tags.BAND
        _draw_lines(painter, lang, lines, px, label['ink'], -new_w / 2 + cut[0] + pad_l + text_w / 2,
                    text_top, (bottom - top) * (1 - 2 * tags.BAND))
        painter.restore()

    def _draw_plain(self, painter, label, lang, text):
        """Text alone (a label added by hand), or text on a plain plate (a tag whose artwork cannot be reused)."""
        cx, cy, w, h = label['box']
        lines = text.split('\n')
        plate = 'fill' in label
        cap = label.get('cap') or h * 0.4 / len(lines)
        own = plate and 'cap' in label          # a curved or stepped tag: a plate as high as its text needs
        if own:
            old_h, h = h, min(h, cap * (1.9 * len(lines) + 0.4))
        room = h * (0.7 if plate else 1)
        px = _fit(lang, lines, _start_size(lang, text, cap), w * (MAX_GROW if plate else 1) - (h * 0.6 if plate else 0),
                  room / len(lines))
        while not plate and px > 6 and _text_size(lang, lines, px)[0] > w:     # text alone must stay inside its box
            px -= 0.5
        painter.save()
        if plate:
            new_w = _text_size(lang, lines, px)[0] + h * 0.6
            angle = math.radians(label['angle'])
            dx = (label['anchor'][0] - 0.5) * (w - new_w)
            dy = (label['anchor'][1] - 0.5) * (old_h - h) if own else 0
            cx += dx * math.cos(angle) - dy * math.sin(angle)
            cy += dx * math.sin(angle) + dy * math.cos(angle)
        painter.translate(cx, cy)
        painter.rotate(label.get('angle', 0))
        if plate:
            pen = QPen(QColor(label['ink']))
            pen.setWidthF(1.5)
            painter.setPen(Qt.PenStyle.NoPen if own else pen)
            painter.setBrush(QColor(label['fill']))
            corner = cap * 0.4 if own else 4
            painter.drawRoundedRect(QRectF(-new_w / 2, -h / 2, new_w, h), corner, corner)
            _draw_lines(painter, lang, lines, px, label['ink'], 0, -room / 2, room)
            painter.restore()
            return
        _draw_lines(painter, lang, lines, px, label.get('ink', '#000000'), 0, -h / 2, h)
        painter.restore()
