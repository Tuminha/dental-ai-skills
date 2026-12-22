#!/usr/bin/env python3
"""Find repeated picture parts in a paper's figures.

It looks for the same field shown twice: in two figures, twice in one figure,
cropped and enlarged (a different magnification label), mirrored or turned.
A second pass compares blot strips (western blots, gels: dark bands on a light
strip) with each other, as is, mirrored or flipped. It lists candidates for a
person to look at. It does not judge why a picture repeats.

Usage:
    python3 figure_overlap.py PAPER.pdf [--json] [--crops FOLDER] [--no-blots]

Needs numpy, and pymupdf or pypdf with pillow. Pictures smaller than 100 px are
skipped. Figures drawn as vector graphics and strong contrast changes are not
checked: no candidate does not prove that the figures are clean.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

try:
    import numpy as np
except ImportError:  # the CLI prints the reason; find_repeats needs numpy
    np = None

SIDE = 640           # every picture is first resized so its longer side is at most this many pixels
BLOCK = 4            # a tile is 8 x 8 blocks of 4 x 4 pixels: 32 pixels
HALF = 2             # stored tiles every half block, in pixels
GRID = 8
TILE = BLOCK * GRID
LEVELS = [0.891 ** k for k in range(9)]  # 1.0 down to 0.40: finds parts shown up to 2.5 times larger
FLAT = 6.0           # tiles with less contrast than this (grey levels) are background and are skipped
SIMPLE = 0.90        # tiles whose two main patterns hold this share of the detail (an edge, a line, stripes) are skipped
EDGE = 0.75          # tiles whose detail mostly runs one way (a tissue edge, a band) are skipped
MOSTLY_EMPTY = 0.6   # tiles with this share of empty light background (slide, paper) are skipped
MATCH = 0.90         # how alike two tiles must be (correlation)
MIN_TILES = 10       # a candidate needs at least this many matching tiles
SHOWN = 10           # the text output lists this many candidates; --json lists all
TABLES, BITS, CAP = 8, 16, 200
AT_ONCE = 100_000    # tiles, and pairs of tiles, handled in one go, to keep the memory low
MIN_SIDE = 100
TURNS = {0: "not turned", 1: "mirrored left-right", 2: "mirrored top-bottom", 3: "turned 180 degrees",
         4: "turned 90 degrees to the left", 5: "turned 90 degrees to the right", 6: "turned 90 degrees and mirrored",
         7: "turned 90 degrees the other way and mirrored"}
UNDO = {TURNS[4]: TURNS[5], TURNS[5]: TURNS[4]}  # the turn that brings b back to a; every other turn undoes itself

# Blot pass. The tile search above skips plain bands on purpose, so blot strips get their own comparison.
BLOT_SIDE = 1600     # pictures are first resized so their longer side is at most this many pixels
INK = 18             # darker than the paper by this many grey levels: drawn, not empty paper
PANEL_FILL = 0.85    # a drawn part that fills this share of its box is a panel (a grey blot strip, a photo)
BAND_FILL = 0.6      # a band drawn straight on white paper fills at least this share of its box
BAND_HIGH = 8        # is at least this many pixels high, and 1.5 to 10 times as wide as high (lines are longer)
STRIP_WIDE = 2.0     # a blot strip is at least this many times as wide as it is tall
STRIP_MIN = (60, 12)  # and at least this many pixels wide and tall
LIGHT = 100          # its background is lighter than this grey level (fluorescence and dark photos are not blots)
SOFT = 0.3           # its bands have soft sides: the steepest step from left to right is under this share of the
                     # band depth (text, lines, charts and most photos are sharper)
SMOOTH = 0.3         # its bands show film or camera grain: less than this share of the pixels inside them (their
                     # darkest, saturated cores left out) equals the average of its neighbours (drawn shapes and
                     # blurred text are smooth)
BLOT_SIZES = tuple(round(0.94 + 0.01 * k, 2) for k in range(13))  # a copy may be up to 6% smaller or larger
BLOT_COARSE = 24     # strips are first compared at about this height in pixels, then at full size
BLOT_NEAR = 0.9      # likeness at the first, coarse comparison needed for the full-size comparison
BLOT_HIGH = 0.7      # the compared part covers at least this share of the lower strip's height
BLOT_WIDE = 0.5      # and this share of the narrower strip's width, and at least twice the lower strip's height
BLOT_MATCH = 0.10    # a pair is reported when the difference is below this (0 = the same picture)
LIMITS = ["very simple patterns (straight edges, lines, stripes, plain bands, tissue edges) are skipped by the "
          "picture-part search; blot strips are compared in a separate pass",
          "a small repeated area (under about a quarter of the picture's shorter side) is often missed",
          "strong changes of contrast or colour can hide a repeat",
          "blot strips are compared whole, or by a part at least half as wide as the narrower strip: a single lane "
          "or band repeated inside one strip, or one lane copied alone, is not checked",
          "a blot strip is found only as a light rectangle at least twice as wide as tall, or as a row of soft bands "
          "on white paper; a whole membrane, a strip that touches text or lines, and a copy resized by more than "
          "6 percent are missed",
          f"pictures smaller than {MIN_SIDE} px are skipped",
          "figures drawn as vector graphics (most charts) are not pictures and are not checked",
          "a damaged picture can come out wrong without a message (a JPEG; with pypdf a fax picture too), so a checked "
          "picture was not always read right",
          "pictures are compared as they are stored: a part can be cut off, covered or turned on the page, and a "
          "one-bit picture is taken as black on white. With pypdf, a photo painted as a fill pattern is not named. "
          "When the pages of a PDF share one list of pictures, the page "
          "named here can be too early, and a stored picture can be one that no page shows. So find both parts on "
          "the page before you keep a candidate",
          "no candidate does not prove that the figures are clean"]


def resize(picture, factor: float):
    """Bilinear resize of a grey picture by `factor`."""
    h, w = picture.shape
    nh, nw = max(1, int(round(h * factor))), max(1, int(round(w * factor)))
    ys = np.clip((np.arange(nh) + 0.5) / factor - 0.5, 0, h - 1.001)
    xs = np.clip((np.arange(nw) + 0.5) / factor - 0.5, 0, w - 1.001)
    y0, x0 = ys.astype(int), xs.astype(int)
    fy, fx = (ys - y0)[:, None], (xs - x0)[None, :]
    p = picture.astype(np.float32)
    return (p[y0][:, x0] * (1 - fy) * (1 - fx) + p[y0 + 1][:, x0] * fy * (1 - fx)
            + p[y0][:, x0 + 1] * (1 - fy) * fx + p[y0 + 1][:, x0 + 1] * fy * fx)


def tiles(picture, step: int):
    """Tile descriptors: 8 x 8 block means, centred and scaled to length 1. Flat tiles are left out.
    Returns (descriptors, x, y) with x and y the top-left corner of each tile, in pixels of `picture`."""
    picture = np.asarray(picture, np.float32)
    h, w = (picture.shape[0] // BLOCK) * BLOCK, (picture.shape[1] // BLOCK) * BLOCK
    if h < TILE or w < TILE:  # before the blur, which cannot take an empty picture
        return np.zeros((0, GRID * GRID), np.float32), np.zeros(0, int), np.zeros(0, int)
    # A light blur, so a copy one pixel off the block grid still gives the same tile.
    picture = _blur(picture, 3)
    blocks = picture[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).mean(axis=(1, 3))
    windows = np.lib.stride_tricks.sliding_window_view(blocks, (GRID, GRID))[::step, ::step]
    rows, cols = windows.shape[:2]
    flat = windows.reshape(rows * cols, GRID * GRID).astype(np.float32)
    # Where a tile is part empty slide, the step from slide to tissue would decide the match, and every
    # tissue edge has one. Fill the empty part with the tissue's own average so only the tissue is compared.
    top = flat.max(axis=1, keepdims=True)
    empty = (flat >= top - 6) & (top >= 170)
    share = empty.mean(axis=1)
    # Cells on the border are half slide, half tissue: count them as empty too.
    grid = np.pad(empty.reshape(-1, GRID, GRID), ((0, 0), (1, 1), (1, 1)))
    empty = (grid[:, 1:-1, 1:-1] | grid[:, :-2, 1:-1] | grid[:, 2:, 1:-1] | grid[:, 1:-1, :-2] | grid[:, 1:-1, 2:])
    empty = empty.reshape(-1, GRID * GRID) & (share[:, None] > 0)
    tissue_mean = (flat * ~empty).sum(axis=1, keepdims=True) / np.maximum((~empty).sum(axis=1, keepdims=True), 1)
    flat = np.where(empty & (share[:, None] < 1), tissue_mean, flat)
    flat = flat - flat.mean(axis=1, keepdims=True)
    spread = flat.std(axis=1)
    keep = (spread >= FLAT) & (share < MOSTLY_EMPTY)
    if keep.any():
        # Straight edges, grid lines and stripes repeat everywhere and mirror onto themselves; tissue does not.
        cells = flat[keep].reshape(-1, GRID, GRID)
        power = np.linalg.eigvalsh(np.einsum("nij,nkj->nik", cells, cells))[:, ::-1]
        simple = power[:, :2].sum(axis=1) / (power.sum(axis=1) + 1e-6) >= SIMPLE
        # A tile whose detail runs mostly one way (one edge, any angle) looks like every other such edge.
        gx, gy = np.diff(cells, axis=2)[:, :-1, :], np.diff(cells, axis=1)[:, :, :-1]
        jxx, jyy, jxy = (gx * gx).sum((1, 2)), (gy * gy).sum((1, 2)), (gx * gy).sum((1, 2))
        coherence = ((jxx - jyy) ** 2 + 4 * jxy ** 2) / ((jxx + jyy) ** 2 + 1e-9)
        simple |= coherence >= EDGE
        keep[np.flatnonzero(keep)[simple]] = False
    flat = flat[keep] / (np.linalg.norm(flat[keep], axis=1, keepdims=True) + 1e-6)
    ys, xs = np.meshgrid(np.arange(rows) * step * BLOCK, np.arange(cols) * step * BLOCK, indexing="ij")
    return flat, xs.ravel()[keep], ys.ravel()[keep]


def turned(picture, turn: int):
    if turn < 4:
        return [picture, picture[:, ::-1], picture[::-1, :], picture[::-1, ::-1]][turn]
    return [np.rot90(picture, 1), np.rot90(picture, 3), picture.T, picture[::-1, ::-1].T][turn - 4]


def box_before_turn(box, turn: int, h: int, w: int):
    """A box [x0, y0, x1, y1] in the turned picture, given back in the picture of h x w pixels before the turn."""
    x0, y0, x1, y1 = box
    if turn in (1, 3):
        x0, x1 = w - x1, w - x0
    if turn in (2, 3):
        y0, y1 = h - y1, h - y0
    if turn == 4:      # turned left: a turned row is an original column counted from the right
        return [w - y1, x0, w - y0, x1]
    if turn == 5:      # turned right: a turned column is an original row counted from the bottom
        return [y0, h - x1, y1, h - x0]
    if turn == 6:
        return [y0, x0, y1, x1]
    if turn == 7:
        return [w - y1, h - x1, w - y0, h - x0]
    return [x0, y0, x1, y1]


def _codes(descriptors, table):
    """The bucket of each tile in one hash table: tiles that look alike mostly share it."""
    return ((descriptors @ table.T) > 0).astype(np.int64) @ (1 << np.arange(BITS)).astype(np.int64)


def _tiles_at_size(picture, level: int):
    """(descriptors, x, y) of the tiles of a picture at one of the LEVELS, x and y in pixels of the picture."""
    scale, parts = LEVELS[level], []
    sized = resize(picture, scale) if level else picture
    # Every half block too: a copy rarely sits exactly on the block grid.
    for ox, oy in ((0, 0), (HALF, 0), (0, HALF), (HALF, HALF)):
        d, x, y = tiles(sized[oy:, ox:], 1)
        parts.append((d, (x + ox) / scale, (y + oy) / scale))
    return tuple(np.concatenate(part) for part in zip(*parts))


def _tile_blocks(norm):
    """The tiles of every picture at every size, in blocks of about AT_ONCE tiles, so that only one block is in
    memory at a time and many small pictures share one: (descriptors, picture, level, x, y)."""
    parts, count = [], 0
    for i, level in np.ndindex(len(norm), len(LEVELS)):
        d, x, y = _tiles_at_size(norm[i][1], level)
        parts.append((d, np.full(len(d), i), np.full(len(d), level), x, y))
        count += len(d)
        if count >= AT_ONCE or (i, level) == (len(norm) - 1, len(LEVELS) - 1):
            block = tuple(np.concatenate(part) for part in zip(*parts))
            parts, count = [], 0
            yield block


def find_repeats(pictures: list[tuple[str, "np.ndarray"]]) -> list[dict]:
    """Candidates of the same picture part shown twice. `pictures` is a list of (label, grey array).

    Each candidate: a, b (labels), tiles (matching tiles), scale (size of the part in b compared with a,
    in pixels of the two arrays), turn, box_a and box_b ([x0, y0, x1, y1] in pixels of each array)."""
    if np is None:
        raise RuntimeError("numpy is needed")
    if not pictures:
        return []
    norm = []
    for label, picture in pictures:
        picture = np.asarray(picture, np.float32)
        factor = min(1.0, SIDE / max(picture.shape))
        norm.append((label, resize(picture, factor) if factor < 1 else picture, factor))

    # The parts to look for: every picture at its own size, in eight turns.
    q_d, q_pic, q_turn, q_x, q_y = [], [], [], [], []
    for i, (_, picture, _) in enumerate(norm):
        for turn in TURNS:
            d, x, y = tiles(turned(picture, turn), 2)
            q_d.append(d)
            q_pic += [np.full(len(d), i)]
            q_turn += [np.full(len(d), turn)]
            q_x += [x]
            q_y += [y]
    Q = np.concatenate(q_d)
    qpic, qturn, qx, qy = map(np.concatenate, (q_pic, q_turn, q_x, q_y))
    del q_d
    if not len(Q):
        return []

    # Candidate pairs by random projections (locality-sensitive hashing), then the exact likeness. The places a part
    # can be found again are every picture at every size, one block of tiles after the other.
    planes = np.random.default_rng(20261219).standard_normal((TABLES, BITS, GRID * GRID)).astype(np.float32)
    qcode = [_codes(Q, table) for table in planes]
    seen = np.zeros((TABLES, 1 << BITS), np.int64)  # how many tiles had each code so far
    pairs = [np.zeros(0, np.int64) for _ in planes]  # query tile and found tile in one number
    places = []
    first = 0
    for D, *place in _tile_blocks(norm):
        for n, table in enumerate(planes):
            dcode = _codes(D, table)
            here = np.bincount(dcode, minlength=1 << BITS)
            seen[n] += here
            common = seen[n][qcode[n]] > CAP  # a very common pattern says nothing
            pairs[n] = pairs[n][~common[pairs[n] >> 32]]
            count = np.where(common, 0, here[qcode[n]])
            order, left, ends = np.argsort(dcode, kind="stable"), (np.cumsum(here) - here)[qcode[n]], np.cumsum(count)
            for low in range(0, int(ends[-1]), AT_ONCE):
                nth = np.arange(low, min(low + AT_ONCE, int(ends[-1])))
                qi = np.searchsorted(ends, nth, "right")
                di = order[left[qi] + nth - (ends[qi] - count[qi])]
                alike = np.einsum("ij,ij->i", Q[qi], D[di]) >= MATCH
                pairs[n] = np.concatenate([pairs[n], (qi[alike] << 32) + first + di[alike]])
        places.append(place)
        first += len(D)
    pic_of, level_of, dx_of, dy_of = map(np.concatenate, zip(*places))
    pairs = np.unique(np.concatenate(pairs))
    qi, di = pairs >> 32, pairs & 0xFFFFFFFF

    # Where each match puts the query tile in the other picture.
    scale = 1 / np.array(LEVELS)[level_of[di]]
    same = qpic[qi] == pic_of[di]
    tx, ty = dx_of[di] - scale * qx[qi], dy_of[di] - scale * qy[qi]
    plain = (qturn[qi] == 0) & (level_of[di] == 0)
    # A tile found again at its own place, at any size, is the tile itself.
    trivial = same & (qturn[qi] == 0) & (np.abs(dx_of[di] - qx[qi]) < TILE) & (np.abs(dy_of[di] - qy[qi]) < TILE)
    # A tile that matches its own picture in two or more other places is a pattern (a grid, a bar edge,
    # a letter), not a picture part: it is left out everywhere. Matches less than a tile apart are one
    # place (a copy that sits between two grid steps matches both).
    echo = same & plain & ~trivial
    low_x, low_y = np.full(len(Q), np.inf), np.full(len(Q), np.inf)
    high_x, high_y = np.full(len(Q), -np.inf), np.full(len(Q), -np.inf)
    np.minimum.at(low_x, qi[echo], dx_of[di[echo]])
    np.minimum.at(low_y, qi[echo], dy_of[di[echo]])
    np.maximum.at(high_x, qi[echo], dx_of[di[echo]])
    np.maximum.at(high_y, qi[echo], dy_of[di[echo]])
    pattern = (high_x - low_x > TILE) | (high_y - low_y > TILE)
    keep = ~trivial & ~pattern[qi]
    qi, di, tx, ty, scale = qi[keep], di[keep], tx[keep], ty[keep], scale[keep]

    found = []
    groups = {}
    for n, key in enumerate(zip(qpic[qi], qturn[qi], pic_of[di], level_of[di])):
        groups.setdefault(key, []).append(n)
    for (a, turn, b, level), members in groups.items():
        members = np.array(members)
        while len(members) >= MIN_TILES:
            bins = np.stack([np.round(tx[members] / 12), np.round(ty[members] / 12)], 1)
            values, counts = np.unique(bins, axis=0, return_counts=True)
            centre = values[counts.argmax()] * 12
            near = members[(np.abs(tx[members] - centre[0]) <= 18) & (np.abs(ty[members] - centre[1]) <= 18)]
            tiles_used = np.unique(qi[near])
            if len(tiles_used) < MIN_TILES or len(np.unique(qx[tiles_used])) < 2 or len(np.unique(qy[tiles_used])) < 2:
                break
            found.append(_candidate(norm, a, b, turn, level, qi[near], di[near], qx, qy, dx_of, dy_of, len(tiles_used)))
            members = np.setdiff1d(members, near)
    # One object matching its own mirror image in the same place (an implant, a tooth) is no repeat. Weaker
    # echoes of it at neighbouring sizes are merged into it first, so they go too.
    return [f for f in _distinct(found) if f["a"] != f["b"] or _overlap(f["box_a"], f["box_b"]) <= 0.5]


def _candidate(norm, a, b, turn, level, qis, dis, qx, qy, dx_of, dy_of, count):
    (label_a, pic_a, fa), (label_b, pic_b, fb) = norm[a], norm[b]
    h, w = pic_a.shape
    x0, y0, x1, y1 = box_before_turn([qx[qis].min(), qy[qis].min(), qx[qis].max() + TILE, qy[qis].max() + TILE],
                                     int(turn), h, w)
    scale_level = 1 / LEVELS[level]
    bx0, by0 = dx_of[dis].min(), dy_of[dis].min()
    bx1, by1 = dx_of[dis].max() + TILE * scale_level, dy_of[dis].max() + TILE * scale_level
    to_a, to_b = 1 / fa, 1 / fb
    return {"a": label_a, "b": label_b, "tiles": int(count), "turn": TURNS[int(turn)],
            "agreement": _agreement(turned(pic_a, turn), pic_b, scale_level, qis, dis, qx, qy, dx_of, dy_of),
            "looks_like": _looks_like(pic_a[int(y0):int(y1), int(x0):int(x1)]),
            "scale": round(float(scale_level * fa / fb), 2),
            "box_a": [int(v * to_a) for v in (x0, y0, x1, y1)],
            "box_b": [int(v * to_b) for v in (bx0, by0, bx1, by1)]}


def _blur(region, k: int):
    """Average over k x k pixels (k odd)."""
    padded = np.pad(region, k // 2 + 1, mode="edge")
    total = padded.cumsum(0).cumsum(1)
    return (total[k:, k:] - total[:-k, k:] - total[k:, :-k] + total[:-k, :-k])[:region.shape[0], :region.shape[1]] / (k * k)


def _detail(region):
    """Medium detail: pixel noise and resizing blur removed, slow shading removed."""
    return _blur(region, 3) - _blur(region, 9)


def _agreement(query, target, scale, qis, dis, qx, qy, dx_of, dy_of) -> float:
    """Pixel by pixel likeness of the matched tiles, each lined up at its own match (panels inside a
    figure can sit a few pixels apart in the copy): about 1 for a copy, near 0 for two parts that only
    share coarse look-alike tiles. The median over the matched tiles."""
    t = target.astype(np.float32)
    best = {}
    for q, d in zip(qis, dis):
        part = query[qy[q]:qy[q] + TILE, qx[q]:qx[q] + TILE].astype(np.float32)
        ys = np.clip(dy_of[d] + scale * np.arange(TILE), 0, t.shape[0] - 1.001)
        xs = np.clip(dx_of[d] + scale * np.arange(TILE), 0, t.shape[1] - 1.001)
        iy, ix = ys.astype(int), xs.astype(int)
        fy, fx = (ys - iy)[:, None], (xs - ix)[None, :]
        other = (t[iy][:, ix] * (1 - fy) * (1 - fx) + t[iy + 1][:, ix] * fy * (1 - fx)
                 + t[iy][:, ix + 1] * (1 - fy) * fx + t[iy + 1][:, ix + 1] * fy * fx)
        one, two = _detail(part).ravel(), _detail(other).ravel()
        one, two = one - one.mean(), two - two.mean()
        score = float(one @ two / (np.linalg.norm(one) * np.linalg.norm(two) + 1e-6))
        best[q] = max(best.get(q, -1.0), score)
    return round(float(np.median(list(best.values()))), 2) if best else 0.0


def _looks_like(region) -> str:
    """'graphic' for text, chart parts, tables and software screens (mostly one light flat colour or very few
    grey levels); 'photo' for tissue, radiographs and other images."""
    values = np.round(region).astype(int).ravel()
    if not len(values):
        return "photo"
    counts = np.bincount(np.clip(values, 0, 255), minlength=256)
    mode = int(counts.argmax())
    flat = counts[max(0, mode - 4):mode + 5].sum() / len(values)
    if (flat > 0.45 and mode > 170) or np.count_nonzero(counts) < 24:
        return "graphic"
    return "photo"


def _overlap(one, two) -> float:
    x0, y0 = max(one[0], two[0]), max(one[1], two[1])
    x1, y1 = min(one[2], two[2]), min(one[3], two[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    smaller = min((one[2] - one[0]) * (one[3] - one[1]), (two[2] - two[0]) * (two[3] - two[1]))
    return inter / smaller if smaller > 0 else 0.0


def _same_finding(one, two) -> bool:
    """The same repeat is found from both sides and at neighbouring sizes: keep it once."""
    straight = (one["turn"] == two["turn"] and one["a"] == two["a"] and one["b"] == two["b"]
                and _overlap(one["box_a"], two["box_a"]) > 0.3 and _overlap(one["box_b"], two["box_b"]) > 0.3)
    crossed = (UNDO.get(one["turn"], one["turn"]) == two["turn"] and one["a"] == two["b"] and one["b"] == two["a"]
               and _overlap(one["box_a"], two["box_b"]) > 0.3 and _overlap(one["box_b"], two["box_a"]) > 0.3)
    return straight or crossed


def _distinct(found: list[dict]) -> list[dict]:
    kept = []
    for finding in sorted(found, key=lambda f: -f["tiles"]):
        if not any(_same_finding(finding, other) for other in kept):
            kept.append(finding)
    return sorted(kept, key=lambda f: (f["looks_like"] != "photo", -f["tiles"]))


def _parts(mask):
    """Connected parts of a boolean mask (4 neighbours), built from its runs along each row.
    One row [x0, y0, x1, y1, area] per part."""
    h, w = mask.shape
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    row, start = np.nonzero(edges == 1)
    end = np.nonzero(edges == -1)[1]
    if not len(row):
        return np.zeros((0, 5), int)
    parent = list(range(len(row)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(row, np.arange(h + 1))
    for r in range(1, h):
        a0, a1, b1 = first[r - 1], first[r], first[r + 1]
        if a0 == a1 or a1 == b1:
            continue
        # A run touches the runs of the row above that end after it starts and start before it ends.
        low = np.searchsorted(end[a0:a1], start[a1:b1], "right")
        high = np.searchsorted(start[a0:a1], end[a1:b1], "left")
        for j in np.flatnonzero(high > low):
            for i in range(low[j], high[j]):
                one, two = root(a0 + i), root(a1 + j)
                if one != two:
                    parent[one] = two
    part = np.unique([root(i) for i in range(len(row))], return_inverse=True)[1].ravel()
    count = int(part.max()) + 1
    x0, y0 = np.full(count, w), np.full(count, h)
    x1, y1 = np.zeros(count, int), np.zeros(count, int)
    np.minimum.at(x0, part, start)
    np.minimum.at(y0, part, row)
    np.maximum.at(x1, part, end)
    np.maximum.at(y1, part, row + 1)
    area = np.bincount(part, weights=end - start, minlength=count)
    return np.stack([x0, y0, x1, y1, area], 1).astype(int)


def _blot_like(picture, box) -> bool:
    """A blot strip: wide, light background, darker bands with soft sides."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w < STRIP_MIN[0] or h < STRIP_MIN[1] or w < STRIP_WIDE * h:
        return False
    # Measured 2 pixels inside the box: its edge can hold a step down from the white paper.
    part = picture[y0 + 2:y1 - 2, x0 + 2:x1 - 2]
    h, w = part.shape
    # The background of each column: its lightest pixels, smoothed along the strip.
    light = np.percentile(part, 95, axis=0)
    k = min(w, h | 1)
    light = np.convolve(np.pad(light, (k // 2, k - 1 - k // 2), mode="edge"), np.ones(k) / k, "valid")
    dark = light[None, :] - part
    depth = float(np.percentile(np.clip(dark, 0, None), 99))
    steep = float(np.percentile(np.abs(np.diff(part, axis=1)), 99))
    if float(np.median(light)) < LIGHT or depth < INK or steep > SOFT * depth:
        return False
    inside = (dark >= 0.3 * depth) & (part > part.min() + 3)
    noise = np.abs(part - _blur(part, 3))[1:-1, 1:-1][inside[1:-1, 1:-1]]
    return len(noise) > 0 and float((noise < 0.05).mean()) < SMOOTH


def _blot_strips(picture):
    """Boxes [x0, y0, x1, y1] of the blot strips of one picture (in its own pixels): grey rectangles on the paper,
    rows of bands drawn straight on white paper, or the whole picture when it is one strip."""
    h, w = picture.shape
    blurred = _blur(picture, 3)
    paper = max(200.0, float(np.percentile(blurred, 99)))
    # A picture that is mostly white paper is a figure; one that is not may be a single strip stored on its own.
    found = [[0, 0, w, h]] if (blurred >= 245).mean() < 0.3 else []
    bands = []
    for x0, y0, x1, y1, area in _parts(blurred < paper - INK).tolist():
        fill = area / ((x1 - x0) * (y1 - y0))
        if fill >= PANEL_FILL:
            found.append([x0, y0, x1, y1])
        elif fill >= BAND_FILL and y1 - y0 >= BAND_HIGH and 1.5 * (y1 - y0) <= x1 - x0 <= 10 * (y1 - y0):
            bands.append([x0, y0, x1, y1])
    # Two or more bands side by side at the same height make a row; the row with some paper around it is a strip.
    rows = []
    for band in sorted(bands):
        for row in rows:
            top, bottom = max(row[1], band[1]), min(row[3], band[3])
            if (bottom - top >= 0.5 * min(row[3] - row[1], band[3] - band[1])
                    and band[0] - row[2] <= 4 * max(row[3] - row[1], band[3] - band[1])):
                row[:4] = [min(row[0], band[0]), min(row[1], band[1]), max(row[2], band[2]), max(row[3], band[3])]
                row[4] += 1
                break
        else:
            rows.append(band + [1])
    for x0, y0, x1, y1, count in rows:
        if count >= 2:
            pad_y, pad_x = max(3, int(0.6 * (y1 - y0))), max(3, int(0.3 * (y1 - y0)))
            found.append([max(0, x0 - pad_x), max(0, y0 - pad_y), min(w, x1 + pad_x), min(h, y1 + pad_y)])
    strips = [box for n, box in enumerate(found) if box not in found[:n] and _blot_like(picture, box)]
    # A strip inside a larger strip of the same picture is the same strip.
    return [box for box in strips
            if not any(other != box and _overlap(box, other) > 0.8 and _area(other) > _area(box) for other in strips)]


def _area(box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _table(picture):
    """Running sums of a picture and of its square, to add up any rectangle at once."""
    picture = picture.astype(np.float64)
    return [np.pad(p, ((1, 0), (1, 0))).cumsum(0).cumsum(1) for p in (picture, picture * picture)]


def _ncc_map(a, b, ready=None):
    """Likeness (correlation) of a and b for every placement of b on a. Returns the map and the shifts ty, tx
    (where b's top-left corner falls on a) and the height and width of the overlap of each placement. `ready` is
    (Fourier size, transform of a, running sums of a) when a is compared with many b: b must fit that size."""
    ha, wa = a.shape
    hb, wb = b.shape
    if ready is None:
        size = (ha + hb - 1, wa + wb - 1)
        ready = (size, np.fft.rfft2(a.astype(np.float64) - a.mean(), size), _table(a))
    size, fourier_a, (sa_table, saa_table) = ready
    b = b.astype(np.float64)
    ty, tx = np.arange(-(hb - 1), ha), np.arange(-(wb - 1), wa)
    both = np.fft.irfft2(fourier_a * np.conj(np.fft.rfft2(b - b.mean(), size)), size)[ty % size[0]][:, tx % size[1]]

    def sums(total, y0, y1, x0, x1):
        return total[y1][:, x1] - total[y0][:, x1] - total[y1][:, x0] + total[y0][:, x0]

    ay0, ay1 = np.maximum(0, ty), np.minimum(ha, ty + hb)
    ax0, ax1 = np.maximum(0, tx), np.minimum(wa, tx + wb)
    high, wide = ay1 - ay0, ax1 - ax0
    count = high[:, None] * wide[None, :]
    # The transform used a minus its mean: shift the sums of a the same way.
    mean_a = sa_table[-1, -1] / (ha * wa)
    sa = sums(sa_table, ay0, ay1, ax0, ax1)
    saa = sums(saa_table, ay0, ay1, ax0, ax1) - 2 * mean_a * sa + count * mean_a ** 2
    sa = sa - count * mean_a
    sb_table, sbb_table = _table(b - b.mean())
    sb = sums(sb_table, ay0 - ty, ay1 - ty, ax0 - tx, ax1 - tx)
    sbb = sums(sbb_table, ay0 - ty, ay1 - ty, ax0 - tx, ax1 - tx)
    spread = np.maximum((saa - sa * sa / count) * (sbb - sb * sb / count), 1e-9)
    return (both - sa * sb / count) / np.sqrt(spread), ty, tx, high, wide


def _difference(a, b, ty: int, tx: int) -> float:
    """Mean difference of the overlap of a and of b placed at (ty, tx), after brightness and contrast are matched,
    in units of the strip's contrast (standard deviation): 0 for the same picture."""
    y0, y1 = max(0, ty) + 1, min(a.shape[0], ty + b.shape[0]) - 1
    x0, x1 = max(0, tx) + 1, min(a.shape[1], tx + b.shape[1]) - 1
    if y1 - y0 < 4 or x1 - x0 < 8:
        return 9.0
    p = a[y0:y1, x0:x1].astype(np.float64)
    q = b[y0 - ty:y1 - ty, x0 - tx:x1 - tx].astype(np.float64)
    return float(np.abs((p - p.mean()) / (p.std() + 1e-6) - (q - q.mean()) / (q.std() + 1e-6)).mean())


def _allowed(ty, tx, high, wide, ha, wa, hb, wb):
    """Placements whose overlap is a long part of both strips (see BLOT_HIGH and BLOT_WIDE)."""
    low = min(ha, hb)
    return ((high >= BLOT_HIGH * low)[:, None]
            & (wide >= max(BLOT_WIDE * min(wa, wb), 2 * low))[None, :])


def _strip_match(a, b):
    """The closest placement of strip b on strip a, b mirrored or flipped and up to 6% smaller or larger.
    Returns (difference, turn, size of b, ty, tx), with ty, tx in pixels of a; turn and size are what was done to b."""
    factor = min(1.0, BLOT_COARSE / min(a.shape[0], b.shape[0]))
    small_a = resize(a, factor) if factor < 1 else a.astype(np.float32)
    largest = [int(round(side * BLOT_SIZES[-1] * factor)) + 2 for side in b.shape]
    fourier = (small_a.shape[0] + largest[0], small_a.shape[1] + largest[1])
    ready = (fourier, np.fft.rfft2(small_a.astype(np.float64) - small_a.mean(), fourier), _table(small_a))
    tries = []
    for turn in range(4):
        for size in BLOT_SIZES[::2]:
            small_b = resize(turned(b, turn), size * factor)
            if min(small_b.shape) < 2:
                continue
            ncc, ty, tx, high, wide = _ncc_map(small_a, small_b, ready)
            ncc = np.where(_allowed(ty, tx, high, wide, *small_a.shape, *small_b.shape), ncc, -2)
            y, x = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
            tries.append((float(ncc[y, x]), turn, size, ty[y] / factor, tx[x] / factor))
    tries.sort(reverse=True)
    best = (9.0, 0, 1.0, 0, 0)
    if not tries or tries[0][0] < BLOT_NEAR:
        return best
    reach = int(np.ceil(3 / factor)) + 2
    for likeness, turn, coarse_size, y_near, x_near in tries[:2]:
        if likeness < BLOT_NEAR:
            break
        for size in BLOT_SIZES:
            if abs(size - coarse_size) > 0.015:
                continue
            sized = resize(turned(b, turn), size) if size != 1 else turned(b, turn).astype(np.float32)
            ncc, ty, tx, high, wide = _ncc_map(a, sized)
            near = (np.abs(ty - y_near) <= reach)[:, None] & (np.abs(tx - x_near) <= reach)[None, :]
            ncc = np.where(near & _allowed(ty, tx, high, wide, *a.shape, *sized.shape), ncc, -2)
            y, x = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
            if ncc[y, x] > -2:
                difference = _difference(a, sized, int(ty[y]), int(tx[x]))
                if difference < best[0]:
                    best = (difference, turn, size, int(ty[y]), int(tx[x]))
    return best


def _blot_pass(pictures):
    """(the picture's label for each blot strip that was compared with another one; candidates). Each candidate: kind,
    a, b (labels), box_a, box_b (the matching parts, [x0, y0, x1, y1] in pixels of each picture), difference, turn (what
    was done to b to match a), scale (size of the part in b compared with a)."""
    if np is None:
        raise RuntimeError("numpy is needed")
    strips = []
    for label, picture in pictures:
        picture = np.asarray(picture, np.float32)
        factor = min(1.0, BLOT_SIDE / max(picture.shape))
        work = resize(picture, factor) if factor < 1 else picture
        for box in _blot_strips(work):
            strips.append((label, factor, box, work[box[1]:box[3], box[0]:box[2]]))
    found, compared = [], set()
    for i, (label_a, fa, box_a, a) in enumerate(strips):
        for j, (label_b, fb, box_b, b) in enumerate(strips[i + 1:], i + 1):
            if label_a == label_b and _overlap(box_a, box_b) > 0:
                continue
            # Compare at the same size in pixels of the stored pictures (they were resized by different factors).
            ratio = fa / fb
            same = resize(b, ratio) if abs(ratio - 1) > 0.005 else b
            # Next to a very large picture a strip can shrink to a few rows. Under 6 rows or 9 columns no placement
            # leaves _difference enough overlap, so the pair could never be reported: skip it.
            if same.shape[0] < 6 or same.shape[1] < 9:
                continue
            compared |= {i, j}
            difference, turn, size, ty, tx = _strip_match(a, same)
            if difference >= BLOT_MATCH:
                continue
            sized_h, sized_w = int(round(same.shape[0] * size)), int(round(same.shape[1] * size))
            y0, y1 = max(0, ty), min(a.shape[0], ty + sized_h)
            x0, x1 = max(0, tx), min(a.shape[1], tx + sized_w)
            back = size * same.shape[1] / b.shape[1]
            part_b = box_before_turn([(x0 - tx) / back, (y0 - ty) / back, (x1 - tx) / back, (y1 - ty) / back],
                                     turn, b.shape[0], b.shape[1])
            found.append({"kind": "blot strip", "a": label_a, "b": label_b,
                          "box_a": [int(round((v + o) / fa)) for v, o in zip((x0, y0, x1, y1), box_a[:2] * 2)],
                          "box_b": [int(round((v + o) / fb)) for v, o in zip(part_b, box_b[:2] * 2)],
                          "difference": round(difference, 3), "turn": TURNS[turn], "scale": round(1 / size, 2)})
    # One strip found as two rows (bands on white paper with a wide gap) gives two candidates: keep one.
    kept = []
    for finding in sorted(found, key=lambda f: f["difference"]):
        for other in kept:
            if (other["a"], other["b"], other["turn"]) == (finding["a"], finding["b"], finding["turn"]) \
                    and _same_row(other["box_a"], finding["box_a"]) and _same_row(other["box_b"], finding["box_b"]) \
                    and _same_order(other, finding):
                for side in ("box_a", "box_b"):
                    one, two = other[side], finding[side]
                    other[side] = [min(one[0], two[0]), min(one[1], two[1]), max(one[2], two[2]), max(one[3], two[3])]
                break
        else:
            kept.append(finding)
    return [strips[i][0] for i in sorted(compared)], kept


def _same_row(one, two) -> bool:
    """Two boxes side by side at the same height (they share most of their height)."""
    shared = min(one[3], two[3]) - max(one[1], two[1])
    return shared >= 0.5 * min(one[3] - one[1], two[3] - two[1])


def _same_order(one, two) -> bool:
    """The two parts keep their left-right order from a to b, or swap it when b was mirrored left-right or turned
    180 degrees. Two different strips that swap places are two copies, not one strip found in two parts."""
    in_a = (two["box_a"][0] + two["box_a"][2]) - (one["box_a"][0] + one["box_a"][2])
    in_b = (two["box_b"][0] + two["box_b"][2]) - (one["box_b"][0] + one["box_b"][2])
    return in_a * in_b < 0 if one["turn"] in (TURNS[1], TURNS[3]) else in_a * in_b > 0


def find_blot_repeats(pictures: list[tuple[str, "np.ndarray"]]) -> list[dict]:
    """Blot strips (dark bands on a light strip, as in western blots and gels) shown twice. `pictures` is a list of
    (label, grey array). See _blot_pass for the fields of each candidate."""
    return _blot_pass(pictures)[1]


def reader_available():
    """'pymupdf', else 'pypdf' (with pillow, as in Claude's code container), else None."""
    try:
        import pymupdf  # noqa: F401
        return "pymupdf"
    except ImportError:
        pass
    try:
        import pypdf  # noqa: F401
        import PIL  # noqa: F401
        return "pypdf"
    except ImportError:
        return None


def _messages(pymupdf) -> list[str]:
    """What pymupdf had to say since the last call, without messages about a colour profile. For most damaged pictures
    it gives a black or half-filled picture and a message, not an error. Reading the messages also clears them, with
    one that MuPDF still holds back; reset_mupdf_warnings() leaves that one for the next picture."""
    return [line for line in pymupdf.TOOLS.mupdf_warnings().splitlines()
            if line.strip() and not any(sound in line for sound in ("ICC", "lcms:", "cmsOpenProfile", "... repeated"))]


def _as_drawn(pymupdf, pix):
    """Grey levels as the page shows them on white paper. pymupdf gives a picture stored as black ink as amounts of
    ink, so as a negative, and it leaves see-through parts black."""
    plain = pix.colorspace is not None and pix.colorspace.name == pymupdf.csGRAY.name
    if pix.colorspace is not None and not plain:
        if pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    values = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
    if not pix.alpha:
        return values.copy()
    white = 255 - values[:, pix.n - 1::pix.n]
    if pix.colorspace is None:
        return white
    return np.minimum(values[:, ::pix.n].astype(np.uint16) + white, 255).astype(np.uint8)  # already blended with black


def _on_white(grey, opacity):
    """The picture on white paper, seen through a mask of any size (0 = see-through, 255 = solid)."""
    rows, columns = ((np.arange(side) + 0.5) * have / side for side, have in zip(grey.shape, opacity.shape))
    opacity = opacity[np.ix_(rows.astype(int), columns.astype(int))]
    return np.round(255 - (255.0 - grey) * (opacity / 255.0)).astype(np.uint8)


def _table_length(doc, written: str) -> int:
    """How many bytes a colour table holds: an object of its own (1 0 R), hex digits (<00ff>) or text ((abc))."""
    if written.endswith("R"):
        place = int(written.split()[0])
        stream = doc.xref_stream(place)
        return len(stream) if stream is not None else _table_length(doc, doc.xref_object(place, compressed=True).strip())
    if written.startswith("<"):
        return len("".join(written[1:-1].split())) // 2
    return len(re.sub(r"\\(\d{1,3}|.)", ".", written[1:-1], flags=re.S))


def _odd_for_pymupdf(doc, row, pix) -> bool:
    """True for the kinds that pymupdf gives without a message but not as the page shows them: a picture stored as
    already blended with its mask, a JPEG 2000 picture with a colour table, and a colour table with entries missing."""
    if row[1] and doc.xref_get_key(row[1], "Matte")[0] != "null":
        return True
    if row[5] != "Indexed":
        return False
    kind, space = doc.xref_get_key(row[0], "ColorSpace")
    if kind == "xref":
        space = doc.xref_object(int(space.split()[0]), compressed=True)
    table = re.search(r"(\d+)\s*(\d+ \d+ R|<[^>]*>|\(.*\))\s*\]$", space, re.S)  # the highest place in it, and the table
    return "JPX" in row[8] or not table or _table_length(doc, table[2]) < (int(table[1]) + 1) * pix.colorspace.n


def grey_by_pymupdf(pymupdf, doc, row):
    """(grey levels as the page shows them, or None when the picture cannot be read; whether it was read only in part,
    or may be read wrongly) for one row of page.get_images(full=True)."""
    pymupdf.TOOLS.store_shrink(100)  # a picture that MuPDF still holds in memory gives no message about its damage
    _messages(pymupdf)  # clears the messages of the picture before
    try:
        pix = pymupdf.Pixmap(doc, row[0])
        grey, odd = _as_drawn(pymupdf, pix), _odd_for_pymupdf(doc, row, pix)
        if row[1]:
            mask = pymupdf.Pixmap(doc, row[1])
            opacity = _as_drawn(pymupdf, mask)
            grey = _on_white(grey, 255 - opacity if mask.colorspace is None else opacity)  # a one-bit mask paints black
    except Exception:  # noqa: BLE001 - pymupdf raises many kinds of error for a damaged picture
        return None, True
    return grey, odd or bool(_messages(pymupdf))


def _held(value):
    """The value itself, where the PDF only points to the place that holds it."""
    return value.get_object() if hasattr(value, "get_object") else value


INKS = ("/Separation", "/DeviceN")  # colour spaces that store amounts of ink, so high is dark
KNOWN = ("/DeviceGray", "/DeviceRGB", "/DeviceCMYK", "/ICCBased")  # colour spaces that pypdf gives as they are


def _pypdf_space(space):
    """(name, colour values per pixel) of a colour space in a PDF."""
    space = _held(space)
    name = _held(space[0]) if isinstance(space, list) else space
    if name == "/ICCBased":
        return name, _held(space[1])["/N"]
    if name == "/DeviceN":
        return name, len(_held(space[1]))
    return name, {"/DeviceRGB": 3, "/CalRGB": 3, "/Lab": 3, "/DeviceCMYK": 4}.get(name, 1)


def _pypdf_filter(stored):
    """The last filter of a stored picture: how its pixels are packed."""
    filters = _held(stored.get("/Filter"))
    return _held(filters[-1]) if isinstance(filters, list) and filters else filters


def _packed(stored) -> bool:
    """True for a JPEG or a fax picture: its bytes are not one value after the other."""
    return _pypdf_filter(stored) in ("/DCTDecode", "/JPXDecode", "/CCITTFaxDecode", "/JBIG2Decode")


def _cut_short(stored) -> bool:
    """True when the PDF holds fewer bytes than the picture has pixels. A JPEG or a fax picture has no such count."""
    if _packed(stored):
        return False
    bits = 1 if _held(stored.get("/ImageMask")) == True else _held(stored.get("/BitsPerComponent", 8))  # noqa: E712 - pypdf's own type
    row = (stored["/Width"] * bits * _pypdf_space(stored.get("/ColorSpace"))[1] + 7) // 8
    return len(stored.get_data()) < row * stored["/Height"]


def _packing_known(stored, bits: int) -> bool:
    """False for ways of packing that some versions of pypdf unpack wrongly. A JPEG 2000 picture keeps its number of bits
    and its own mask inside, where pypdf does not tell them."""
    packed, keys = _pypdf_filter(stored), _held(stored.get("/DecodeParms", stored.get("/DP")))
    keys = _held(keys[-1]) if isinstance(keys, list) and keys else keys
    keys = {name: _held(value) for name, value in keys.items()} if isinstance(keys, dict) else {}
    row_filter = keys.get("/Predictor", 1)
    return (packed not in ("/JBIG2Decode", "/JPXDecode") and keys.get("/ColorTransform", 1) == 1
            and not any(keys.get(name) == True for name in ("/BlackIs1", "/EncodedByteAlign"))  # noqa: E712 - pypdf's type
            and (row_filter == 1 or (row_filter >= 10 and bits == 8 and packed == "/FlateDecode")))


def _known_to_pypdf(stored) -> bool:
    """True for the kinds of picture that this script is known to read right with pypdf. All others count as read only
    in part: pypdf gives many rare kinds wrongly and says nothing."""
    space = _held(stored.get("/ColorSpace"))
    name, values = _pypdf_space(space)
    bits = 1 if _held(stored.get("/ImageMask")) == True else _held(stored.get("/BitsPerComponent", 8))  # noqa: E712
    decode = [float(_held(level)) for level in _held(stored.get("/Decode")) or []]
    if "/Matte" in stored or bits not in ((1, 2, 4, 8) if values == 1 else (8,)) or not _packing_known(stored, bits):
        return False
    if name == "/Indexed":
        base, each = _pypdf_space(space[1])
        table = _held(space[3])
        levels = table.get_data() if hasattr(table, "get_data") else getattr(table, "original_bytes", table)
        packed = _pypdf_filter(stored)
        return (base in KNOWN and (packed == "/FlateDecode" or each == 1)
                and decode in ([], [0, 2 ** bits - 1]) and len(levels) >= (_held(space[2]) + 1) * each)
    if name in INKS:
        inks = _held(space[1])
        if (inks if isinstance(inks, list) else [inks]) != ["/Black"] or _held(_held(space[3]).get("/N", 1)) != 1:
            return False
    elif name is not None and name not in KNOWN:
        return False
    return decode in ([], [0, 1] * values) or (values == 1 and decode == [1, 0])


def _through_grey_table(stored, table):
    """A picture stored as places in a table of grey levels: pypdf gives the places, not the levels."""
    levels = table.get_data() if hasattr(table, "get_data") else getattr(table, "original_bytes", table)
    places = np.frombuffer(stored.get_data(), np.uint8)[:stored["/Width"] * stored["/Height"]]
    return np.frombuffer(bytes(levels)[:256].ljust(256, b"\0"), np.uint8)[places].reshape(stored["/Height"], stored["/Width"])


def grey_by_pypdf(images, place: int):
    """The same two values as grey_by_pymupdf, for one entry of pypdf's page.images. pypdf is quiet where it cannot give
    what the page shows, so a picture cut short, one with a mask it does not apply, one it logs a message about, one
    written inside the page's text and every kind that _known_to_pypdf does not name count as read only in part."""
    import io
    import logging
    from PIL import Image
    said = []
    ear = logging.Handler()
    ear.emit = said.append
    log = logging.getLogger("pypdf")
    before = log.propagate
    log.addHandler(ear)
    log.propagate = False  # pypdf's own words do not go to the screen
    try:
        picture = images[place]
        ref = getattr(picture, "indirect_reference", None)
        stored = ref.get_object() if ref is not None else {}
        image = picture.image
        opacity = np.asarray(image.getchannel("A")) if "A" in image.getbands() else None
        grey = np.asarray(image.convert("L"), np.uint8)
        doubt = not stored
        if stored:
            parts = [stored] + ([_held(stored["/SMask"])] if "/SMask" in stored else [])
            doubt = "/Mask" in stored or any(_cut_short(part) or not _known_to_pypdf(part) for part in parts)
            space = _held(stored.get("/ColorSpace"))
            if _pypdf_space(space)[0] == "/Indexed" and _pypdf_space(space[1])[1] == 1:
                if stored["/BitsPerComponent"] == 8 and _pypdf_space(space[1])[0] not in INKS:
                    grey = _through_grey_table(stored, _held(space[3]))
                else:
                    doubt = True
            # pypdf turns some pictures stored as ink round and others not, and saves a JPEG it turned round as a JPEG
            # again, which adds noise. So the stored values are turned round here.
            ink, bits, raw = _pypdf_space(space)[0] in INKS, _held(stored.get("/BitsPerComponent")), None
            if _pypdf_filter(stored) == "/DCTDecode":
                jpeg = Image.open(io.BytesIO(stored.get_data()))
                raw = np.asarray(jpeg, np.uint8) if jpeg.mode == "L" else None
            elif ink and bits == 8 and _pypdf_space(space)[1] == 1 and not _packed(stored):
                raw = np.frombuffer(stored.get_data(), np.uint8)[:stored["/Width"] * stored["/Height"]].reshape(
                    stored["/Height"], stored["/Width"])
            if raw is not None:
                turned_round = [_held(level) for level in _held(stored.get("/Decode", []))] == [1, 0]
                grey = 255 - raw if ink != turned_round else raw
            doubt = doubt or (ink and raw is None)
        if opacity is not None:
            grey = _on_white(grey, opacity)
    except Exception:  # noqa: BLE001 - pypdf and pillow raise many kinds of error for a damaged picture
        return None, True
    finally:
        log.removeHandler(ear)
        log.propagate = before
    return grey.copy(), bool(doubt or said)


def pictures_in(pdf: pathlib.Path, reader: str | None = None):
    """Grey arrays of the pictures stored in the PDF, with their page. A picture object drawn on several pages is read
    once and listed in `reused`; so is a large one drawn twice on one page (first_page and page are the same then). The
    last value holds the page numbers of the pictures that were left out, one per picture: {"small": [...],
    "unreadable": [...]}. "unreadable" also counts a picture that came out as one plain grey, and one that could be read
    only in part or may be read wrongly: what could be read of it is still compared. `reader` is 'pymupdf' or 'pypdf'; by
    default the first one installed."""
    pages = _pages_by_pypdf(pdf) if (reader or reader_available()) == "pypdf" else _pages_by_pymupdf(pdf)
    pictures, info, reused = [], {}, []
    drawn_on, large, seen = {}, set(), set()  # for each stored picture: the first page that draws it, its size, read or not
    left_out = {"small": [], "unreadable": []}
    for page, (rows, lost, small) in enumerate(pages, 1):
        left_out["unreadable"] += [page] * lost
        left_out["small"] += [page] * small
        listed = {key: times for key, times, _ in rows}  # a page can list a picture under two names
        for key, times in listed.items():
            if times and drawn_on.setdefault(key, page) != page:
                reused.append({"first_page": drawn_on[key], "page": page})
            if times > 1 and key in large:
                reused.append({"first_page": page, "page": page})
        for index, (key, times, read) in enumerate(rows, 1):
            if key in seen:
                continue
            seen.add(key)
            grey, damaged = read()
            if grey is None:
                left_out["unreadable"].append(page)
                continue
            if min(grey.shape) < MIN_SIDE:
                left_out["small"].append(page)
                continue
            large.add(key)
            if times > 1:
                reused.append({"first_page": page, "page": page})
            plain = grey.min() == grey.max()
            if damaged or plain:
                left_out["unreadable"].append(page)
            if plain:
                continue
            label = f"page {page} picture {index}"
            pictures.append((label, grey))
            info[label] = {"page": page, "picture": index, "size": [grey.shape[1], grey.shape[0]]}
    return pictures, info, reused, left_out


def _pages_by_pymupdf(pdf):
    """For each page: its pictures as (key, times drawn on this page, function that reads it), and how many pictures it
    draws that are not in its list: large ones written inside the page's text together with those missing in the PDF, and
    small ones. A picture that is drawn often counts once."""
    import collections
    import pymupdf
    # MuPDF's messages would land in the --json output.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    doc = pymupdf.open(pdf)
    marks = {}  # for each stored picture the digest of its pixels: pymupdf names a drawn picture only by that
    for page in doc:
        _messages(pymupdf)
        try:
            drawn = page.get_image_info(hashes=True)
        except Exception:  # noqa: BLE001 - the pictures in the page's list are still read
            drawn = []
        missing = sum("XObject" in line for line in _messages(pymupdf))
        listed, owners = page.get_images(full=True), collections.defaultdict(set)
        for row in listed:
            if row[0] not in marks:
                try:
                    marks[row[0]] = pymupdf.Pixmap(doc, row[0]).digest
                except Exception:  # noqa: BLE001 - grey_by_pymupdf names it
                    marks[row[0]] = None
            owners[marks[row[0]]].add(row[0])
        times, inside = collections.Counter(), {}
        for row in drawn:
            same = owners.get(row["digest"])
            if same:
                # Of two stored pictures with the same pixels, also when their masks differ, one gets the drawing: "twice"
                # can mean one of each.
                times[max(same)] = times[max(same)] + 1 if len(same) == 1 else 1
            else:
                inside[row["digest"]] = row
        if inside and any(what == "fill-shade" for what, *_ in page.get_bboxlog()):
            # pymupdf gives a colour gradient as an RGB picture with one pixel for each point of the page
            inside = {mark: row for mark, row in inside.items() if row["size"] != 3 * row["width"] * row["height"]
                      or row["transform"][:4] != (row["width"], 0, 0, row["height"])}
        sides = [min(row["width"], row["height"]) for row in inside.values()]
        large = sum(side >= MIN_SIDE for side in sides)
        yield [(row[0], times[row[0]], lambda row=row: grey_by_pymupdf(pymupdf, doc, row)) for row in listed], (
            large + missing), len(sides) - large


def _drawn_by_pypdf(holder, content, reader, forms: dict, outer=None):
    """What a page, or a form it draws, shows: how often each stored picture, by its (number, generation), and under
    "lost" and "small" the pictures pypdf does not list (missing in the PDF, or written inside a form's text) and the
    forms it cannot read. `forms` keeps the answer for each form; `outer` is the page's own list of resources, for a form
    without one."""
    import collections
    from pypdf.generic import ContentStream
    resources = _held(holder.get("/Resources")) or outer or {}
    names = _held(resources.get("/XObject"))
    names = names if isinstance(names, dict) else {}
    drawn, before = collections.Counter(), set()
    for values, what in ContentStream(content, reader).operations if content is not None else ():
        if what == b"INLINE IMAGE" and outer is not None:
            keys = values["settings"]
            side = min(_held(keys.get(short, keys.get(full, 0))) for short, full in (("/W", "/Width"), ("/H", "/Height")))
            drawn["lost" if side >= MIN_SIDE else "small"] += 1
        if what != b"Do" or not values:
            continue
        place = names.raw_get(values[0]) if values[0] in names else None
        thing = _held(place)
        if not hasattr(thing, "get_data"):
            drawn["lost"] += 1
        elif _held(thing.get("/Subtype")) == "/Form":
            if place.idnum not in forms:
                forms[place.idnum] = collections.Counter()  # a form that calls itself draws nothing more
                try:
                    forms[place.idnum] = _drawn_by_pypdf(thing, thing, reader, forms, resources)
                except Exception:  # noqa: BLE001 - pypdf raises many kinds of error for a damaged or very long drawing
                    forms[place.idnum] = collections.Counter(lost=1)
            drawn.update({what: times for what, times in forms[place.idnum].items()
                          if place.idnum not in before or what not in ("lost", "small")})
            before.add(place.idnum)
        else:
            drawn[place.idnum, place.generation] += 1
    return drawn


def _pages_by_pypdf(pdf):
    """As _pages_by_pymupdf. pypdf lists the pictures written inside the page's text itself, but not those in a form. It
    can list one such picture again for each form of the page, under the same name."""
    import collections
    import pypdf
    reader = pypdf.PdfReader(str(pdf))
    forms = {}
    for number, page in enumerate(reader.pages):
        try:
            images = page.images
            names = images.keys()
        except Exception:  # noqa: BLE001 - a page whose pictures cannot be listed counts as one unreadable picture
            yield [], 1, 0
            continue
        try:
            drawn = _drawn_by_pypdf(page, page.get_contents(), reader, forms)
        except Exception:  # noqa: BLE001 - the pictures listed above are still compared, and the page is named
            drawn = collections.Counter(lost=1)
        rows = []
        for place, name in enumerate(names):
            try:
                ref = getattr(images[place], "indirect_reference", None)
            except Exception:  # noqa: BLE001 - the picture is counted as unreadable when it is read
                ref = None
            key = (ref.idnum, ref.generation) if ref is not None else (number, str(name))
            rows.append((key, drawn[key], lambda images=images, place=place: grey_by_pypdf(images, place)))
        yield rows, drawn["lost"], drawn["small"]


def save_crops(folder: pathlib.Path, number: int, finding: dict, arrays: dict, name: str = "candidate") -> str:
    """The two matching parts side by side, as one PNG, for a person to look at. Blot strips, which are wide,
    are shown one above the other."""
    folder.mkdir(parents=True, exist_ok=True)
    parts = []
    for side in ("a", "b"):
        x0, y0, x1, y1 = finding[f"box_{side}"]
        picture = arrays[finding[side]]
        parts.append(picture[max(0, y0):y1, max(0, x0):x1].astype(np.float32))
    if finding.get("kind") == "blot strip":
        width = max(1, min(1200, max(p.shape[1] for p in parts)))
        parts = [resize(p, width / p.shape[1])[:, :width] if p.size else np.zeros((1, width)) for p in parts]
        gap = np.full((12, width), 255, np.float32)
        joined = np.vstack([parts[0], gap, parts[1]])
    else:
        height = max(1, min(400, max(p.shape[0] for p in parts)))
        parts = [resize(p, height / p.shape[0])[:height] if p.size else np.zeros((height, 1)) for p in parts]
        gap = np.full((height, 12), 255, np.float32)
        joined = np.hstack([parts[0], gap, parts[1]])
    return _save_png(np.clip(joined, 0, 255).astype(np.uint8), folder / f"{name}-{number}.png")


def _save_png(picture: np.ndarray, path: pathlib.Path) -> str:
    picture = np.ascontiguousarray(picture)
    try:
        from PIL import Image
        Image.fromarray(picture).save(path)
    except ImportError:
        import pymupdf
        pymupdf.Pixmap(pymupdf.csGRAY, picture.shape[1], picture.shape[0], picture.tobytes(), False).save(path)
    return str(path)


def save_open_first(folder: pathlib.Path) -> str:
    """A very small picture (a black cross) to open before the others. In some code environments an opened picture
    comes back as text, about one token per character: the reader sees that here, before a large one fills its memory."""
    folder.mkdir(parents=True, exist_ok=True)
    cross = np.full((24, 24), 255, np.uint8)
    cross[10:14, 4:20] = cross[4:20, 10:14] = 0
    return _save_png(cross, folder / "open-first.png")


def _low_detail(pictures) -> list[str]:
    """Labels of the pictures too faint, too plain or too thin for the tile search: fewer tiles than a candidate needs."""
    return [label for label, picture in pictures
            if len(tiles(resize(picture, min(1.0, SIDE / max(picture.shape))), 2)[0]) < MIN_TILES]


def _pages(numbers: list[int]) -> str:
    """'page 4' or 'pages 1, 3', each page once."""
    pages = sorted(set(numbers))
    return ("page " if len(pages) == 1 else "pages ") + ", ".join(map(str, pages))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pdf", type=pathlib.Path)
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--crops", type=pathlib.Path, help="save each candidate's two parts side by side here")
    parser.add_argument("--no-blots", action="store_true", help="skip the blot-strip pass")
    args = parser.parse_args(argv)
    if np is None or reader_available() is None:
        print("figure_overlap: cannot run here: needs numpy, and pymupdf or pypdf with pillow. "
              "Compare the figure panels by eye instead and say so in the report. Before you open a picture file, make "
              "a very small picture and open that: if letters and digits come back, open no picture file.", file=sys.stderr)
        return 2
    open_first = save_open_first(args.crops) if args.crops else None
    pictures, info, reused, left_out = pictures_in(args.pdf)
    small, unreadable = left_out["small"], left_out["unreadable"]
    arrays = dict(pictures)
    findings = []
    find = find_repeats(pictures)
    for number, finding in enumerate(find, 1):
        entry = {"a": {**info[finding["a"]], "box": finding["box_a"]},
                 "b": {**info[finding["b"]], "box": finding["box_b"]},
                 "tiles": finding["tiles"], "scale": finding["scale"], "turn": finding["turn"],
                 "looks_like": finding["looks_like"], "agreement": finding["agreement"]}
        if args.crops:
            entry["crop"] = save_crops(args.crops, number, finding, arrays)
        findings.append(entry)
    strips, found = ([], []) if args.no_blots else _blot_pass(pictures)
    compared = set(strips) | {finding[side] for finding in find for side in ("a", "b")}
    low = [info[label]["page"] for label in _low_detail(pictures) if label not in compared]
    checked = len(pictures) - len(low)
    report = {"pdf": str(args.pdf), "pictures_checked": checked, "skipped_small": len(small),
              "unreadable_pictures": len(unreadable), "same_picture_object_on_two_pages": reused,
              "findings": findings, "limits": LIMITS,
              "blot_check": "off" if args.no_blots else "on"}
    if not checked or small or unreadable or low:
        report["coverage"] = "partial" if checked else "not_checked"
        report["small_picture_pages"] = sorted(set(small))
        report["unreadable_picture_pages"] = sorted(set(unreadable))
        report["low_detail_picture_pages"] = sorted(set(low))
    if open_first:
        report["open_first"] = open_first
    blots = []
    if not args.no_blots:
        for number, finding in enumerate(found, 1):
            entry = {"kind": finding["kind"], "a": {**info[finding["a"]], "box": finding["box_a"]},
                     "b": {**info[finding["b"]], "box": finding["box_b"]},
                     "difference": finding["difference"], "scale": finding["scale"], "turn": finding["turn"]}
            if args.crops:
                entry["crop"] = save_crops(args.crops, number, finding, arrays, name="blot-candidate")
            blots.append(entry)
        report["blot_strips_checked"] = len(strips)
        report["blot_findings"] = blots
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    if open_first:
        print(f"Before any other picture, open {open_first} (a black cross). If letters and digits come back instead of a "
              "picture, open no picture file: you would not see it, and one can fill your memory. Compare on the pages of "
              "the PDF you were given.")
    print(f"Figure overlap check: {checked} pictures checked, {len(small)} small ones skipped.")
    if not checked:
        print("No picture was checked: compare the figures by eye and say so in the report.")
    if small:
        print(f"The small pictures were not compared. Look by eye for figure panels among them (many are logos, "
              f"dates or pieces of a chart), first listed on {_pages(small)}.")
    if unreadable:
        print(f"{len(unreadable)} picture{'s' * (len(unreadable) > 1)} could not be read in full, came out as one plain "
              f"grey, or may be read wrongly. Compare every figure by eye on {_pages(unreadable)}.")
    if low:
        print(f"{len(low)} picture{'s' * (len(low) > 1)} had too little detail for the search (faint, plain or thin, such "
              f"as a dark photo or a chart with few marks). Compare them by eye, first listed on {_pages(low)}.")
    if checked:
        print(f"Candidates to look at by eye: {len(findings)}, photos first, most matching tiles first")
    for number, f in enumerate(findings[:SHOWN], 1):
        a, b = f["a"], f["b"]
        place = "inside the same picture" if (a["page"], a["picture"]) == (b["page"], b["picture"]) else ""
        print(f"{number}. Page {a['page']} picture {a['picture']} box {a['box']}  <->  "
              f"page {b['page']} picture {b['picture']} box {b['box']} {place}".rstrip())
        print(f"   looks like a {f['looks_like']}; {f['tiles']} matching tiles; "
              f"the second part is {f['scale']} times the size of the first; "
              f"{f['turn']}; pixel agreement {f['agreement']} (1 = identical)."
              + (f" Side by side: {f['crop']}" if f.get("crop") else ""))
    if len(findings) > SHOWN:
        print(f"{len(findings) - SHOWN} more candidates with fewer matching tiles: run with --json to list them.")
    if args.no_blots:
        print("Blot strips: not compared (--no-blots).")
    elif checked:
        print(f"Blot strips: {report['blot_strips_checked']} compared with each other; "
              f"candidates to look at by eye: {len(blots)}, most alike first")
    for number, f in enumerate(blots[:SHOWN], 1):
        a, b = f["a"], f["b"]
        place = "inside the same picture" if (a["page"], a["picture"]) == (b["page"], b["picture"]) else ""
        print(f"B{number}. Page {a['page']} picture {a['picture']} box {a['box']}  <->  "
              f"page {b['page']} picture {b['picture']} box {b['box']} {place}".rstrip())
        print(f"   blot strip; difference {f['difference']} (0 = the same picture; pairs at {BLOT_MATCH} or more "
              f"are not listed); the second strip is {f['scale']} times the size of the first; {f['turn']}."
              + (f" One above the other: {f['crop']}" if f.get("crop") else ""))
    if len(blots) > SHOWN:
        print(f"{len(blots) - SHOWN} more blot candidates: run with --json to list them.")
    for row in reused:
        print("Note: the same picture object is drawn " + (
            f"twice on page {row['page']}." if row["first_page"] == row["page"] else
            f"on page {row['first_page']} and page {row['page']}.")
              + " Read both legends: one picture for two samples, groups or time points is a repeat.")
    print("Limits: " + "; ".join(LIMITS) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
