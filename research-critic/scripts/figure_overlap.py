#!/usr/bin/env python3
"""Find repeated picture parts in a paper's figures.

It looks for the same field shown twice: in two figures, twice in one figure,
cropped and enlarged (a different magnification label), or mirrored. It lists
candidates for a person to look at. It does not judge why a picture repeats.

Usage:
    python3 figure_overlap.py PAPER.pdf [--json] [--crops FOLDER]

Needs numpy and pymupdf. Pictures smaller than 100 px are skipped. Figures
drawn as vector graphics, turns by 90 degrees and strong contrast changes are
not checked: no candidate does not prove that the figures are clean.
"""

from __future__ import annotations

import argparse
import json
import pathlib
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
MIN_SIDE = 100
TURNS = {0: "not turned", 1: "mirrored left-right", 2: "mirrored top-bottom", 3: "turned 180 degrees",
         4: "turned 90 degrees to the left", 5: "turned 90 degrees to the right", 6: "turned 90 degrees and mirrored",
         7: "turned 90 degrees the other way and mirrored"}
UNDO = {TURNS[4]: TURNS[5], TURNS[5]: TURNS[4]}  # the turn that brings b back to a; every other turn undoes itself
LIMITS = ["very simple patterns (straight edges, lines, stripes, plain bands, tissue edges) are skipped",
          "a small repeated area (under about a quarter of the picture's shorter side) is often missed",
          "strong changes of contrast or colour can hide a repeat",
          f"pictures smaller than {MIN_SIDE} px are skipped",
          "figures drawn as vector graphics (most charts) are not pictures and are not checked",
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
    # A light blur, so a copy one pixel off the block grid still gives the same tile.
    picture = _blur(np.asarray(picture, np.float32), 3)
    h, w = (picture.shape[0] // BLOCK) * BLOCK, (picture.shape[1] // BLOCK) * BLOCK
    if h < TILE or w < TILE:
        return np.zeros((0, GRID * GRID), np.float32), np.zeros(0, int), np.zeros(0, int)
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


def find_repeats(pictures: list[tuple[str, "np.ndarray"]]) -> list[dict]:
    """Candidates of the same picture part shown twice. `pictures` is a list of (label, grey array).

    Each candidate: a, b (labels), tiles (matching tiles), scale (size of the part in b compared with a,
    in pixels of the two arrays), turn, box_a and box_b ([x0, y0, x1, y1] in pixels of each array)."""
    if np is None:
        raise RuntimeError("numpy is needed")
    norm = []
    for label, picture in pictures:
        picture = np.asarray(picture, np.float32)
        factor = min(1.0, SIDE / max(picture.shape))
        norm.append((label, resize(picture, factor) if factor < 1 else picture, factor))

    # Every picture at every size: the places a part can be found again.
    db_d, db_pic, db_level, db_x, db_y = [], [], [], [], []
    for i, (_, picture, _) in enumerate(norm):
        for level, scale in enumerate(LEVELS):
            sized = resize(picture, scale) if level else picture
            # Every half block too: a copy rarely sits exactly on the block grid.
            for ox, oy in ((0, 0), (HALF, 0), (0, HALF), (HALF, HALF)):
                d, x, y = tiles(sized[oy:, ox:], 1)
                db_d.append(d)
                db_pic += [np.full(len(d), i)]
                db_level += [np.full(len(d), level)]
                db_x += [(x + ox) / scale]
                db_y += [(y + oy) / scale]
    D = np.concatenate(db_d)
    pic_of, level_of = np.concatenate(db_pic), np.concatenate(db_level)
    dx_of, dy_of = np.concatenate(db_x), np.concatenate(db_y)

    # The parts to look for: every picture at its own size, in four turns.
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
    if not len(Q) or not len(D):
        return []

    # Candidate pairs by random projections (locality-sensitive hashing), then the exact likeness.
    planes = np.random.default_rng(20261219).standard_normal((TABLES, BITS, GRID * GRID)).astype(np.float32)
    weights = (1 << np.arange(BITS)).astype(np.int64)
    pairs = []
    for table in planes:
        dcode = ((D @ table.T) > 0).astype(np.int64) @ weights
        qcode = ((Q @ table.T) > 0).astype(np.int64) @ weights
        order = np.argsort(dcode, kind="stable")
        sorted_codes = dcode[order]
        left = np.searchsorted(sorted_codes, qcode, "left")
        count = np.searchsorted(sorted_codes, qcode, "right") - left
        count[count > CAP] = 0  # a very common pattern says nothing
        qi = np.repeat(np.arange(len(Q)), count)
        start = np.repeat(left - np.concatenate([[0], np.cumsum(count)[:-1]]), count)
        di = order[start + np.arange(count.sum())]
        alike = np.einsum("ij,ij->i", Q[qi], D[di]) >= MATCH
        pairs.append(np.stack([qi[alike], di[alike]], 1))
    pairs = np.unique(np.concatenate(pairs), axis=0)
    qi, di = pairs[:, 0], pairs[:, 1]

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


def pictures_in(pdf: pathlib.Path, reader: str | None = None):
    """Grey arrays of the pictures stored in the PDF, with their page. A picture object drawn on several
    pages is read once and listed in `reused`. `reader` is 'pymupdf' or 'pypdf'; by default the first
    one installed."""
    if (reader or reader_available()) == "pypdf":
        return _pictures_pypdf(pdf)
    import pymupdf
    doc = pymupdf.open(pdf)
    pictures, info, reused, small, seen = [], {}, [], 0, {}
    for page_number, page in enumerate(doc, 1):
        for index, row in enumerate(page.get_images(full=True), 1):
            xref = row[0]
            if xref in seen:
                reused.append({"first_page": seen[xref], "page": page_number})
                continue
            seen[xref] = page_number
            try:
                pix = pymupdf.Pixmap(doc, xref)
                if pix.alpha:
                    pix = pymupdf.Pixmap(pix, 0)
                if pix.colorspace is None:
                    continue
                if pix.n != 1:
                    if pix.colorspace.n not in (1, 3):
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
            except Exception:  # noqa: BLE001 - an unreadable picture is skipped, the others are still checked
                continue
            if min(pix.width, pix.height) < MIN_SIDE:
                small += 1
                continue
            rows = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)
            label = f"page {page_number} picture {index}"
            pictures.append((label, rows[:, :pix.width].copy()))
            info[label] = {"page": page_number, "picture": index, "size": [pix.width, pix.height]}
    return pictures, info, reused, small


def _pictures_pypdf(pdf: pathlib.Path):
    import pypdf
    pictures, info, reused, small, seen = [], {}, [], 0, {}
    for page_number, page in enumerate(pypdf.PdfReader(str(pdf)).pages, 1):
        try:
            images = list(page.images)
        except Exception:  # noqa: BLE001 - a page whose pictures cannot be listed is skipped
            continue
        for index, image_file in enumerate(images, 1):
            ref = getattr(image_file, "indirect_reference", None)
            key = (ref.idnum, ref.generation) if ref is not None else None
            if key is not None and key in seen:
                reused.append({"first_page": seen[key], "page": page_number})
                continue
            if key is not None:
                seen[key] = page_number
            try:
                grey = np.asarray(image_file.image.convert("L"), np.uint8)
            except Exception:  # noqa: BLE001 - an unreadable picture is skipped, the others are still checked
                continue
            if min(grey.shape) < MIN_SIDE:
                small += 1
                continue
            label = f"page {page_number} picture {index}"
            pictures.append((label, grey.copy()))
            info[label] = {"page": page_number, "picture": index, "size": [grey.shape[1], grey.shape[0]]}
    return pictures, info, reused, small


def save_crops(folder: pathlib.Path, number: int, finding: dict, arrays: dict) -> str:
    """The two matching parts side by side, as one PNG, for a person to look at."""
    folder.mkdir(parents=True, exist_ok=True)
    parts = []
    for side in ("a", "b"):
        x0, y0, x1, y1 = finding[f"box_{side}"]
        picture = arrays[finding[side]]
        parts.append(picture[max(0, y0):y1, max(0, x0):x1].astype(np.float32))
    height = max(1, min(400, max(p.shape[0] for p in parts)))
    parts = [resize(p, height / p.shape[0])[:height] if p.size else np.zeros((height, 1)) for p in parts]
    gap = np.full((height, 12), 255, np.float32)
    joined = np.ascontiguousarray(np.clip(np.hstack([parts[0], gap, parts[1]]), 0, 255).astype(np.uint8))
    path = folder / f"candidate-{number}.png"
    try:
        from PIL import Image
        Image.fromarray(joined).save(path)
    except ImportError:
        import pymupdf
        pymupdf.Pixmap(pymupdf.csGRAY, joined.shape[1], joined.shape[0], joined.tobytes(), False).save(path)
    return str(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pdf", type=pathlib.Path)
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--crops", type=pathlib.Path, help="save each candidate's two parts side by side here")
    args = parser.parse_args(argv)
    if np is None or reader_available() is None:
        print("figure_overlap: cannot run here: needs numpy, and pymupdf or pypdf with pillow. "
              "Compare the figure panels by eye instead and say so in the report.", file=sys.stderr)
        return 2
    pictures, info, reused, small = pictures_in(args.pdf)
    arrays = dict(pictures)
    findings = []
    for number, finding in enumerate(find_repeats(pictures), 1):
        entry = {"a": {**info[finding["a"]], "box": finding["box_a"]},
                 "b": {**info[finding["b"]], "box": finding["box_b"]},
                 "tiles": finding["tiles"], "scale": finding["scale"], "turn": finding["turn"],
                 "looks_like": finding["looks_like"], "agreement": finding["agreement"]}
        if args.crops:
            entry["crop"] = save_crops(args.crops, number, finding, arrays)
        findings.append(entry)
    report = {"pdf": str(args.pdf), "pictures_checked": len(pictures), "skipped_small": small,
              "same_picture_object_on_two_pages": reused, "findings": findings, "limits": LIMITS}
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"Figure overlap check: {len(pictures)} pictures checked, {small} small ones skipped.")
    if not pictures:
        print("No pictures stored in this PDF: compare the figures by eye and say so in the report.")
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
    for row in reused:
        print(f"Note: the same picture object is drawn on page {row['first_page']} and page {row['page']}.")
    print("Limits: " + "; ".join(LIMITS) + ".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
