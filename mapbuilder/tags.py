"""Finds the name tags in a transparent label layer and cuts each into reusable artwork.

A tag is a solid shape (box, ribbon) with a name on it. Lines, pins and dots are thinner than a tag,
so they disappear when the layer's opaque area is eroded; what survives is one blob per tag.

Each tag is then looked at upright (rotated so its long side is horizontal) as a "sprite":

    | left cap | padding |  T E X T  | padding | right cap |
    0          cut[0]    text_span[0]  [1]     cut[1]      w

The caps hold the border, corners and ribbon tails. Between them the artwork is the same in every
column, so a tag for a longer or shorter name is the two caps with one clean column repeated between.
"""
import math

import numpy as np
from PIL import Image, ImageFilter

THIN = 6          # anything narrower than 2*THIN+1 pixels is a line or pin, not a tag
MIN_SIDE = 16     # a tag is at least this many pixels high
PAD = 10          # margin kept around a tag for its soft shadow
SOLID = 128       # alpha from which a pixel is artwork; below it is shadow
BAND = 0.18       # share of the tag's height ignored at top and bottom when looking for the text


def _label(mask):
    """Connected regions of a boolean array -> (int array of region numbers from 1, count)."""
    h, w = mask.shape
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    parent, runs, prev = [0], [], []
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for y in range(h):
        row = []
        for x0, x1 in zip(np.flatnonzero(edges[y] == 1), np.flatnonzero(edges[y] == -1)):
            n = 0
            for p0, p1, pn in prev:
                if p0 < x1 and x0 < p1:           # touches a run in the row above
                    if n:
                        parent[find(pn)] = find(n)
                    else:
                        n = pn
            if not n:
                n = len(parent)
                parent.append(n)
            row.append((x0, x1, n))
            runs.append((y, x0, x1, n))
        prev = row
    number, out = {}, np.zeros((h, w), np.int32)
    for y, x0, x1, n in runs:
        out[y, x0:x1] = number.setdefault(find(n), len(number) + 1)
    return out, len(number)


def _grow(mask, r):
    return np.array(Image.fromarray(mask).filter(ImageFilter.MaxFilter(2 * r + 1)))


def _shrink(mask, r):
    return np.array(Image.fromarray(mask).filter(ImageFilter.MinFilter(2 * r + 1)))


def pins(rgba):
    """Where a layer's red pins are (boolean array). A pin that touches a tag is not part of it."""
    r, g, b = (rgba[..., i].astype(np.int16) for i in range(3))
    red = (rgba[..., 3] >= SOLID) & (r > 130) & (r - g > 70) & (r - b > 70)
    regions, count = _label(red)
    round_ones = []
    for n in np.flatnonzero(np.bincount(regions.ravel(), minlength=1) >= 50):
        if n == 0:
            continue
        ys, xs = np.nonzero(regions == n)
        h, w = np.ptp(ys) + 1, np.ptp(xs) + 1
        if 8 <= min(h, w) and max(h, w) <= min(60, 1.5 * min(h, w)) and len(ys) > 0.6 * h * w:
            round_ones.append(n)
    return _grow(np.isin(regions, round_ones), 2) & (rgba[..., 3] > 0)


def _fit_box(ys, xs):
    """Smallest rotated rectangle around the points -> (cx, cy, w, h, angle), w the long side.
    angle is clockwise on screen, in degrees, between -90 and 90; an upright fit wins a near tie."""
    def extent(deg):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        u, v = xs * c + ys * s, -xs * s + ys * c
        return u.min(), u.max() + 1, v.min(), v.max() + 1
    def area(deg):
        u0, u1, v0, v1 = extent(deg)
        return (u1 - u0) * (v1 - v0)
    best = min(range(-89, 91), key=area)
    best = min((best + d / 4 for d in range(-4, 5)), key=area)
    if area(0) <= 1.05 * area(best):
        best = 0
    u0, u1, v0, v1 = extent(best)
    if v1 - v0 > u1 - u0 and best != 0:           # keep the long side as the width
        best = best - 90 if best > 0 else best + 90
        u0, u1, v0, v1 = extent(best)
    c, s = math.cos(math.radians(best)), math.sin(math.radians(best))
    um, vm = (u0 + u1) / 2, (v0 + v1) / 2
    return um * c - vm * s, um * s + vm * c, u1 - u0, v1 - v0, best


def upright(image, box, angle, pad=PAD, resample=Image.BICUBIC):
    """The part of a PIL image under a rotated box, turned upright, with `pad` pixels around it."""
    cx, cy, w, h = box
    out_w, out_h = round(w) + 2 * pad, round(h) + 2 * pad
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    # output pixel (x, y) is read from the image at centre + R(angle) * (x - out_w/2, y - out_h/2)
    return image.transform((out_w, out_h), Image.AFFINE, (
        c, -s, cx - c * out_w / 2 + s * out_h / 2,
        s, c, cy - s * out_w / 2 - c * out_h / 2), resample=resample)


def _luma(rgb):
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def _hex(rgb):
    return '#%02x%02x%02x' % tuple(int(round(float(v))) for v in rgb[:3])


def _letters(dark, solid, black):
    """The letters on a tag -> [(x0, y0, x1, y1)]: dark regions that hold some of the darkest pixels (`black`) and
    do not reach the tag's rim, as its border and the folds of a ribbon do."""
    regions, _ = _label(dark)
    rim = _grow(~np.pad(solid, 1), 2)[1:-1, 1:-1]
    found = []
    for n in set(np.unique(regions[black]).tolist()) - {0} - set(np.unique(regions[rim]).tolist()):
        ys, xs = np.nonzero(regions == n)
        if np.ptp(ys) >= 7 and np.ptp(xs) + 1 > 0.12 * np.ptp(ys):       # thinner is the side of a border
            found.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))

    def around(box):
        """How many of the others lie inside this one: the outline of a plate goes around its letters."""
        return sum(box[0] < (x0 + x1) / 2 < box[2] and box[1] < (y0 + y1) / 2 < box[3] for x0, y0, x1, y1 in found) - 1
    return [box for box in found if around(box) < 2]


def slice_sprite(sprite, pad=PAD):
    """Where the caps end and the text sits in an upright tag sprite (RGBA array).
    -> dict(cut=[l, r], text_span=[l, r], rows=[top, bottom], lines, cap, ink), or None if no text is found, or
    dict(cap) if the tag is not one straight plate (it is curved or stepped), so that letters lie outside the cut.
    cut and text_span are in pixels from the tag's left edge; rows are the name plate's, from its top edge;
    cap is the height of a capital letter; ink is the text colour."""
    body = sprite[pad:-pad, pad:-pad].astype(np.float32)
    h, w = body.shape[:2]
    luma, solid = _luma(body), body[..., 3] >= 200
    if solid.sum() < 20:
        return None
    paper = float(np.median(luma[solid]))
    darkest = float(np.percentile(luma[solid], 2))
    if paper - darkest < 40:
        return None
    dark = solid & (luma < paper - 0.4 * (paper - darkest))
    letters = _letters(dark, solid, solid & (luma < darkest + 0.25 * (paper - darkest)))
    odd = dict(cap=float(np.median([y1 - y0 for _, y0, _, y1 in letters]))) if letters else None
    # the rows the name plate itself covers: a ribbon's tails hang lower than its plate
    plate = np.flatnonzero(solid[:, w // 3:w - w // 3].mean(axis=1) > 0.9)
    if len(plate) < 8:
        return odd
    top, bottom = int(plate[0]), int(plate[-1]) + 1
    rows = slice(top + round((bottom - top) * BAND), bottom - round((bottom - top) * BAND))
    clean = (solid[rows] & ~dark[rows]).all(axis=0)          # columns that are plain tag colour
    inked = dark[rows].any(axis=0)
    if any((y0 + y1) / 2 < top or (y0 + y1) / 2 > bottom for _, y0, _, y1 in letters):
        return odd

    def plain_run(start, step):
        """The run of like, clean columns that begins beside the name -> its far end, or None. It stops at the
        border of the name plate, so it never reaches the tails of a ribbon."""
        columns = range(start, w if step > 0 else -1, step)
        near = next((x for x in columns[:12] if 0 <= x + 2 * step < w and clean[[x, x + step, x + 2 * step]].all()), None)
        if near is None:
            return None
        near += 2 * step                                     # past the soft edge of the letter
        like, end = body[top:bottom, near, :3], near
        for x in range(near, w if step > 0 else -1, step):
            if not clean[x] or np.abs(body[top:bottom, x, :3] - like).mean() > 8:
                break
            end = x
        return end
    if letters:
        a, b = plain_run(min(x0 for x0, _, _, _ in letters) - 1, -1), plain_run(max(x1 for _, _, x1, _ in letters), 1)
    else:
        found = np.flatnonzero(clean)
        a, b = (int(found[0]), int(found[-1])) if len(found) else (None, None)
    if a is None or b is None or b - a < 6:
        return odd
    left, right = a, b + 1                                   # cut = first clean column / one past the last
    ink_cols = np.flatnonzero(inked[left:right]) + left
    if not len(ink_cols):
        return None
    text_l, text_r = int(ink_cols[0]), int(ink_cols[-1]) + 1
    if letters:
        text_l, text_r = min(x0 for x0, _, _, _ in letters), max(x1 for _, _, x1, _ in letters)
    ink_rows = np.flatnonzero(dark[rows, text_l:text_r].any(axis=1))
    gaps = np.flatnonzero(np.diff(ink_rows) > 2)
    starts, ends = np.r_[ink_rows[0], ink_rows[gaps + 1]], np.r_[ink_rows[gaps], ink_rows[-1]]
    text_dark = dark[rows, text_l:text_r]
    ink = body[rows, text_l:text_r][text_dark]
    ink = ink[_luma(ink) <= np.percentile(_luma(ink), 40)][:, :3].mean(axis=0)
    return dict(cut=[int(left), int(right)], text_span=[text_l, text_r], rows=[top, bottom], lines=len(starts),
                cap=float(np.median(ends - starts + 1)), ink=_hex(ink))


def find_tags(rgba):
    """All tags in a layer (RGBA array) -> list of dicts: box, angle, anchor, and slice_sprite()'s fields.
    A tag whose artwork cannot be cut up (no text found, or a shape that is not one plate) has box, angle,
    anchor, and its two colours: fill and ink; and cap, if its letters were found."""
    pin = pins(rgba)
    rgba = np.where(pin[..., None], 0, rgba).astype(np.uint8)
    solid = rgba[..., 3] >= SOLID
    blobs = _grow(_shrink(solid, THIN), THIN) & solid
    labels, count = _label(blobs)
    near_tag = _grow(blobs, 3)
    layer = Image.fromarray(rgba)
    # what a tag is attached to: opaque artwork that is not part of any tag (a pin, a leader line)
    other = Image.fromarray((((solid & ~near_tag) | pin) * 255).astype(np.uint8))
    tags = []
    for n in range(1, count + 1):
        ys, xs = np.nonzero(labels == n)
        if len(ys) < MIN_SIDE * MIN_SIDE:
            continue
        cx, cy, w, h, angle = _fit_box(ys.astype(np.float64), xs.astype(np.float64))
        if h > 1.8 * w:                        # a tag on end, beside a river: its name is read upwards
            w, h, angle = h, w, -90
        if h < MIN_SIDE:
            continue
        box = [round(float(cx), 1), round(float(cy), 1), round(w), round(h)]
        tag = dict(box=box, angle=float(angle), anchor=[0.5, 0.5])
        near = np.array(upright(other, box, angle, resample=Image.BILINEAR)) > 128
        ay, ax = np.nonzero(near)
        if len(ay) >= 6:                       # hold the side that touches a pin or line in place
            tag['anchor'] = [round(float(np.clip((ax.mean() - PAD) / box[2], 0, 1)), 2),
                             round(float(np.clip((ay.mean() - PAD) / box[3], 0, 1)), 2)]
        sprite = np.array(upright(layer, box, angle))
        cut = slice_sprite(sprite)
        if not cut or 'cut' not in cut:
            pixels = sprite[PAD:-PAD, PAD:-PAD]
            pixels = pixels[pixels[..., 3] >= SOLID].astype(np.float32)
            order = np.argsort(_luma(pixels))
            cut = dict(cut or {}, fill=_hex(np.median(pixels[:, :3], axis=0)), ink=_hex(pixels[order[:max(1, len(order) // 50)], :3].mean(axis=0)))
        tag.update(cut)
        tags.append(tag)
    tags.sort(key=lambda t: (round(t['box'][1] / 40), t['box'][0]))
    return tags


def _attached(loose, edge):
    """Of the solid pixels around a tag (`loose`), those that are something else attached to it: a pin, a line.
    Such a thing runs on past the tag's margin, so it reaches `edge`, the margin's outer rim. What ends inside
    the margin is the tag's own: the thin points of a ribbon's tails."""
    regions, _ = _label(loose)
    return np.isin(regions, np.unique(regions[edge & loose])) & loose


def tag_sprite(layer, tag, pad=PAD):
    """A tag's own artwork, upright (RGBA array): the tag with its shadow, without pins or lines beside it."""
    sprite = np.array(upright(layer, tag['box'], tag['angle'], pad))
    outside = np.ones(sprite.shape[:2], bool)
    outside[pad - 2:-pad + 2, pad - 2:-pad + 2] = False
    edge = np.ones(sprite.shape[:2], bool)
    edge[2:-2, 2:-2] = False
    sprite[_attached(outside & (sprite[..., 3] >= SOLID), edge)] = 0
    return sprite


def stretch(sprite, cut, middle, pad=PAD):
    """The sprite with `middle` pixels between its caps in place of what was there."""
    left, right = pad + cut[0], pad + cut[1]
    column = np.median(sprite[:, left:left + 3], axis=1).astype(np.uint8)
    return np.concatenate([sprite[:, :left], np.repeat(column[:, None], middle, axis=1), sprite[:, right:]], axis=1)


def erase(rgba, tag, pad=PAD):
    """Removes a tag and its shadow from a layer (RGBA array, changed in place); pins and lines stay."""
    cx, cy, w, h = tag['box']
    reach = math.hypot(w, h) / 2 + pad + 2
    y0, y1 = max(0, int(cy - reach)), min(rgba.shape[0], int(cy + reach) + 1)
    x0, x1 = max(0, int(cx - reach)), min(rgba.shape[1], int(cx + reach) + 1)
    ys, xs = np.mgrid[y0:y1, x0:x1]
    c, s = math.cos(math.radians(tag['angle'])), math.sin(math.radians(tag['angle']))
    u = np.abs((xs + 0.5 - cx) * c + (ys + 0.5 - cy) * s)
    v = np.abs(-(xs + 0.5 - cx) * s + (ys + 0.5 - cy) * c)
    part = rgba[y0:y1, x0:x1]
    inside = (u <= w / 2 + 2) & (v <= h / 2 + 2)
    margin = (u <= w / 2 + pad) & (v <= h / 2 + pad) & ~inside
    edge = margin & ((u > w / 2 + pad - 2) | (v > h / 2 + pad - 2))
    part[inside | (margin & ~_attached(margin & (part[..., 3] >= SOLID), edge))] = 0
