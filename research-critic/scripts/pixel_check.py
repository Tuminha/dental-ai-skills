#!/usr/bin/env python3
"""Are two picture parts one picture shown twice? The doubt step of the figure check.

Give two parts, each a picture file or a picture stored in a PDF, with a box. The check looks for the middle of the
first part inside the second, which may be shifted, resized, turned, mirrored or flipped, brighter or darker. Both parts are
set to the same mean and a spread of 64 grey levels, so contrast does not decide the number. It
gives the mean grey difference of the closest 90 percent of pixels, so box edges and a label do not decide it, with
one of three words:

    same       up to 5: one picture shown twice; only noise differs
    unsure     between 5 and 7: the number does not settle it; look at the difference picture
    different  7 or more: no match found between the two boxes. "Different" never closes a case: real copies get
               this word too, above all in microscope pictures

When one of the two parts is faint (its grey levels spread by less than 15 of 255), noise decides the number: the check
gives the number and always says unsure.

It adds no detail. It only moves and resizes what is there and rescales its grey levels.

Usage:
    python3 pixel_check.py FIRST X0,Y0,X1,Y1 SECOND X0,Y0,X1,Y1 [--out DIFFERENCE.png] [--json]

FIRST and SECOND are a picture file (PNG, TIFF, JPEG), or PAPER.pdf:PAGE:PICTURE for a picture stored in a PDF,
numbered as figure_overlap.py prints it ("page 7 picture 2"). Boxes are in pixels of that picture; "all" takes the
whole picture. Needs numpy and pillow, and pymupdf or pypdf to read a PDF.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

try:
    import numpy as np
except ImportError:  # the CLI prints the reason
    np = None

SAME = 5.0        # a difference up to this is one picture shown twice
DIFFERENT = 7.0   # a difference of this or more is no match between the two boxes
WORK = 600        # the first part is compared at most this many pixels on its longer side, the second at the same scale
COARSE = 160      # the first search runs with the first part at most this many pixels on its longer side
STEPS = 41        # the first search tries at most this many shifts along each side
TRIM = 0.1        # the first part's middle, without this share of its height and width at each edge, is
                  # looked for inside the second part: hand-drawn box edges often hold other things
SIZES = (0.94, 0.97, 1.0, 1.03, 1.06)  # tried around the second part's own size and around the first part's size
KEEP = 4          # alignments (turn and size) carried from the first search to the fine one
FINE = 0.03       # the fine search walks the width up and down from there by up to this share, then one pixel
SHARE = 0.9       # the difference is the mean of the closest 90 percent of pixels: the 10 percent that differ
                  # most (box edges, a label, a line) do not decide it
SPREAD = 64.0     # both parts are set to this spread (standard deviation, grey levels) before the difference is taken,
                  # so contrast does not decide it; blot strips in the figure test had spreads of 58 to 85
FLAT = 4.0        # a part with less contrast than this (standard deviation, grey levels) has too little detail
FAINT = 15.0      # when the compared area of a part has less contrast than this, noise decides the number: always unsure
MIN_SIDE = 6      # a box must keep at least this many pixels each way
TURNS = {0: "not turned", 1: "mirrored left-right", 2: "mirrored top-bottom", 3: "turned 180 degrees",
         4: "turned 90 degrees to the left", 5: "turned 90 degrees to the right", 6: "turned 90 degrees and mirrored",
         7: "turned 90 degrees the other way and mirrored"}  # as figure_overlap.py names them
UNDO = {4: 5, 5: 4}  # the second part is turned back onto the first; every other turn undoes itself
MEANING = {
    "same": "One picture shown twice: after lining up, the two parts differ only by noise.",
    "unsure": "The number does not settle it. Look at the difference picture: text, labels or arrows inside a box "
              "raise the number, so draw boxes without them and run again.",
    "different": "No match found between the two boxes. This does not rule out a copy, and the difference picture may "
                 "line them up at the wrong place: drop the pair only when the legend explains it, or when the tissue "
                 "or the bands themselves differ and you can name how.",
    "faint": "At least one part is faint, so noise decides the number: it does not show a copy, and it does not show two "
             "different pictures. Look at the difference picture and at the largest original you can get.",
    "flat": "Too little detail to compare: a part is nearly blank.",
    "damaged": "{} could not be read in full, or may be read wrongly. That can make the number too low or too high: use "
               "the journal's figure file.",
}
LIMITS = [
    "The limits 5 and 7 were set after looking at 9 pairs from 4 papers and 6 made-up test pairs: 4 blot "
    "strips shown twice scored 0.9 to 1.7, a histogram shown twice with other printed numbers 2.2, "
    "made-up copies resized or printed narrower 4.1 and 4.2, two flow plots that overlap in part 6.6, 3 pairs of "
    "different blot strips 7.1 to 15.0 (GAPDH, at 7.1, is close to the limit) and made-up different strips 13.3 to "
    "19.3.",
    "A first test on 30 other pairs from 3 retracted papers did not confirm them: of 3 pairs that a retraction "
    "notice names as copies, 1 scored same and 2 faint ones scored different (10.2 and 25.0). None of 8 pairs taken "
    "from two different papers scored same.",
    "Different never rules out a copy. On BioFors, a public set of pictures from biomedical papers with marked "
    "repeats, and with the marked boxes given, the word was different for 224 of 370 microscope pairs marked as "
    "repeats (and 262 of 370 without a mark) and for 68 of 474 blot pairs marked as repeats (and 386 of 474 without "
    "a mark).",
    "Both parts are set to one contrast first, so in a faint part the noise counts as much as the detail of a "
    "strong one. Below a spread of 15 grey levels the word is always unsure. That limit was set after looking at "
    "those 30 pairs and is not yet tested on others.",
    "One smooth band has little detail, so its shape decides the number: 2 pairs of neighbour lanes in one strip "
    "scored same (3.8 and 4.7) and the notice does not name them. On a single band, same is not a sign of a copy: compare "
    "the whole strip, or look for the same specks and marks around the band.",
    "It looks for the middle of the first box (80 percent of each side) inside the second box. A repeated part "
    "inside a larger box can score as unsure or different: draw boxes on the part that may repeat, the second a "
    "little larger than the first.",
    "The 10 percent of pixels that differ most do not count, so a small change inside a copy (one pasted band, an "
    "erased speck) can still give same. Look at the difference picture for a dark spot.",
    "Changes other than a shift, a resize (by up to about 9 percent, or to the size of the first box), a turn by 90 "
    "or 180 degrees, a mirror or flip and a straight brightness and contrast change raise the number: a turn by "
    "another angle, a curve, a filter.",
    "A picture in a PDF is compared as it is stored. The page can cut off, cover or turn a part of it, a one-bit picture "
    "is taken as black on white, and a damaged picture can come out wrong without a message (a JPEG; with pypdf a fax "
    "picture too): check that both boxes show what the page shows.",
    "A copy saved again with strong compression, or read from a small printed picture, scores higher than a clean "
    "copy: use the largest original picture you have.",
]


class BoxError(ValueError):
    """A box or picture the check cannot use; the CLI prints it and exits with 2."""


def _resize(picture, high: int, wide: int):
    from PIL import Image
    return np.asarray(Image.fromarray(np.ascontiguousarray(picture, np.float32)).resize((wide, high), Image.BILINEAR),
                      np.float32)


def _turned(picture, turn: int):
    if turn < 4:
        return [picture, picture[:, ::-1], picture[::-1, :], picture[::-1, ::-1]][turn]
    return [np.rot90(picture, 1), np.rot90(picture, 3), picture.T, picture[::-1, ::-1].T][turn - 4]


def _cut(picture, box):
    h, w = picture.shape
    if box is None:
        return picture
    x0, y0, x1, y1 = max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])
    if x1 - x0 < MIN_SIDE or y1 - y0 < MIN_SIDE:
        raise BoxError(f"box {list(box)} leaves less than {MIN_SIDE} x {MIN_SIDE} pixels inside a picture of "
                       f"{w} x {h} pixels")
    return picture[y0:y1, x0:x1]


def _matched(template, window):
    """The window's grey levels rescaled to the template's mean and spread."""
    return (window - window.mean()) / (window.std() + 1e-6) * template.std() + template.mean()


def _score(template, window, share: float = 1.0) -> float:
    """Mean grey difference of the closest `share` of pixels, after the window is rescaled to the template."""
    d = np.abs(template - _matched(template, window)).ravel()
    if share < 1.0:
        k = max(1, int(share * d.size))
        d = np.partition(d, k - 1)[:k]
    return float(d.mean())


def _search(template, field, steps=(1, 1), around=None, reach: int = 0, share: float = 1.0):
    """(difference, y, x) of the best place for the template inside the field."""
    th, tw = template.shape
    best = (math.inf, 0, 0)
    ys, xs = range(0, field.shape[0] - th + 1, steps[0]), range(0, field.shape[1] - tw + 1, steps[1])
    if around is not None:
        ys = range(max(0, around[0] - reach), min(field.shape[0] - th, around[0] + reach) + 1)
        xs = range(max(0, around[1] - reach), min(field.shape[1] - tw, around[1] + reach) + 1)
    for y in ys:
        for x in xs:
            e = _score(template, field[y:y + th, x:x + tw], share)
            if e < best[0]:
                best = (e, y, x)
    return best


def _small(n: int, factor: float) -> int:
    return max(1, round(n * factor))


def align(a, b):
    """Look for the middle of part a inside part b, turned, resized and shifted. Returns (result, a's middle, the
    matching place of b with a's grey levels), or (result, None, None) when a part has too little detail. Sizes and
    shifts in the result are in pixels of a."""
    work = min(1.0, WORK / max(a.shape))
    a_w = _resize(a, max(MIN_SIDE, round(a.shape[0] * work)), max(MIN_SIDE, round(a.shape[1] * work)))
    b_w = _resize(b, max(MIN_SIDE, round(b.shape[0] * work)), max(MIN_SIDE, round(b.shape[1] * work)))
    empty = {"difference": None, "verdict": "unsure", "meaning": MEANING["flat"], "turn": None,
             "second_resized": None, "shift": None, "compared": None}
    if a_w.std() < FLAT or b_w.std() < FLAT:
        return empty, None, None
    my, mx = max(1, round(TRIM * a_w.shape[0])), max(1, round(TRIM * a_w.shape[1]))
    template = a_w[my:a_w.shape[0] - my, mx:a_w.shape[1] - mx]
    if template.std() < FLAT:
        return empty, None, None
    coarse = min(1.0, COARSE / max(a_w.shape))
    t_c = _resize(template, _small(template.shape[0], coarse), _small(template.shape[1], coarse))
    tried = []
    for turn in TURNS:
        t = _turned(b_w, turn)
        for wide0, high0 in {(1.0, 1.0), (a_w.shape[1] / t.shape[1], a_w.shape[0] / t.shape[0])}:
            for size in SIZES:
                high, wide = round(t.shape[0] * high0 * size), round(t.shape[1] * wide0 * size)
                if high < template.shape[0] or wide < template.shape[1]:
                    continue
                field = _resize(t, max(t_c.shape[0], _small(high, coarse)), max(t_c.shape[1], _small(wide, coarse)))
                steps = tuple(max(1, math.ceil((f - n + 1) / STEPS)) for f, n in zip(field.shape, t_c.shape))
                e, y, x = _search(t_c, field, steps)
                tried.append((e, turn, high, wide, y, x, steps))
    if not tried:
        raise BoxError("the second box is smaller than the middle of the first, even resized by 6 percent: "
                       "draw the second box a little larger than the first")
    kept, seen = [], set()
    for e, turn, high, wide, y, x, steps in sorted(tried):
        if (turn, high, wide) not in seen and len(kept) < KEEP:
            seen.add((turn, high, wide))
            kept.append((turn, high, wide, y, x, steps))
    best = None
    for turn, high, wide, y, x, steps in kept:
        t = _turned(b_w, turn)
        reach = math.ceil(max(steps) / coarse) + math.ceil(1 / coarse) + 2

        def fit(w, place, near):
            h = round(high * w / wide)
            if h < template.shape[0] or w < template.shape[1]:
                return (math.inf, 0, 0, None)
            field = _resize(t, h, w)
            return (*_search(template, field, around=place, reach=near), field)

        w, here = wide, fit(wide, (round(y / coarse), round(x / coarse)), reach)
        step = max(1, math.ceil(FINE * wide))
        while here[3] is not None:
            moved = False
            for nxt in (w - step, w + step):
                scale = nxt / w
                there = fit(nxt, (round(here[1] * scale), round(here[2] * scale)), 2 + math.ceil(abs(nxt - w) / 2))
                if there[0] < here[0]:
                    w, here, moved = nxt, there, True
                    break
            if not moved:
                if step == 1:
                    break
                step = max(1, step // 2)
        if here[3] is None:
            continue
        e, fy, fx = _search(template, here[3], around=(here[1], here[2]), reach=2, share=SHARE)
        if best is None or e < best[0]:
            best = (e, turn, here[3], fy, fx)
    if best is None:
        raise BoxError("no place in the second box could hold the middle of the first: draw the second box a little "
                       "larger than the first")
    e, turn, field, fy, fx = best
    th, tw = template.shape
    window = _matched(template, field[fy:fy + th, fx:fx + tw])
    e = float(e) * SPREAD / float(template.std())
    verdict = "same" if e <= SAME else "different" if e >= DIFFERENT else "unsure"
    meaning = MEANING[verdict]
    if min(float(template.std()), float(field[fy:fy + th, fx:fx + tw].std())) < FAINT:
        verdict, meaning = "unsure", MEANING["faint"]
    t_shape = _turned(b_w, turn).shape
    result = {"difference": round(e, 1), "verdict": verdict, "meaning": meaning, "turn": TURNS[UNDO.get(turn, turn)],
              "second_resized": [round(field.shape[1] / t_shape[1], 3), round(field.shape[0] / t_shape[0], 3)],
              "shift": [round((fx - mx) / work), round((fy - my) / work)],
              "compared": [round(tw / work), round(th / work)]}
    return result, template, window


def check(first, box_a, second, box_b) -> dict:
    """Compare part box_a of picture `first` with part box_b of picture `second` (grey arrays; boxes [x0, y0, x1, y1]
    in pixels, or None for the whole picture). Returns difference, verdict ('same', 'unsure' or 'different'),
    meaning, turn (from the first part to the second), second_resized ([wide, high] factors that fit the second part,
    once turned, to the first), shift ([x, y]) and compared ([wide, high] of the shared area)."""
    a = _cut(np.asarray(first, np.float32), box_a)
    b = _cut(np.asarray(second, np.float32), box_b)
    return align(a, b)[0]


def _figure_overlap():
    """figure_overlap.py from this folder: both scripts read a stored picture with the same lines."""
    import importlib.util
    path = pathlib.Path(__file__).with_name("figure_overlap.py")
    if not path.is_file():
        raise BoxError("figure_overlap.py must be in the same folder to read a picture stored in a PDF")
    spec = importlib.util.spec_from_file_location("figure_overlap", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pdf_picture(pdf: pathlib.Path, page: int, index: int):
    """(grey picture, whether it could be read only in part) for what figure_overlap.py calls "page P picture N". One
    that cannot be read, or that came out as one plain grey, is refused."""
    name = f"page {page} picture {index} of {pdf.name}"
    grey, damaged = _stored_picture(pdf, page, index)
    if grey is None or grey.min() == grey.max():
        raise BoxError(f"{name} could not be read, or is one plain grey: use the journal's figure file")
    return grey.astype(np.float32), damaged


def _stored_picture(pdf: pathlib.Path, page: int, index: int):
    """(grey picture or None, whether it is damaged)."""
    fo = _figure_overlap()
    try:
        import pymupdf
    except ImportError:
        pymupdf = None
    if pymupdf is not None:
        pymupdf.TOOLS.mupdf_display_errors(False)  # MuPDF's messages would land in the --json output
        pymupdf.TOOLS.mupdf_display_warnings(False)
        doc = pymupdf.open(pdf)
        if not 1 <= page <= len(doc):
            raise BoxError(f"{pdf.name} has {len(doc)} pages, not page {page}")
        images = doc[page - 1].get_images(full=True)
        if not 1 <= index <= len(images):
            raise BoxError(f"page {page} of {pdf.name} stores {len(images)} pictures, not picture {index}")
        return fo.grey_by_pymupdf(pymupdf, doc, images[index - 1])
    import pypdf
    pages = pypdf.PdfReader(str(pdf)).pages
    if not 1 <= page <= len(pages):
        raise BoxError(f"{pdf.name} has {len(pages)} pages, not page {page}")
    try:
        images = pages[page - 1].images
        count = len(images)
    except Exception:  # noqa: BLE001 - pypdf raises many kinds of error for a damaged page
        raise BoxError(f"the pictures of page {page} of {pdf.name} could not be read: use the journal's figure "
                       "file") from None
    if not 1 <= index <= count:
        raise BoxError(f"page {page} of {pdf.name} stores {count} pictures, not picture {index}")
    return fo.grey_by_pypdf(images, index - 1)


def _known_scale(grey):
    """(grey levels 0 to 255, whether the scale is a guess) of a file that holds plain numbers. The scale is taken from
    the largest number: 0 to 1, 0 to 255 or 16 bits. Any other file is stretched to 0 to 255, which makes a faint
    picture look clear, so its scale counts as a guess."""
    low, high = float(grey.min()), float(grey.max())
    for top in (1.0, 255.0, 65535.0):
        if 0 <= low and high <= top:
            return grey * (255.0 / top), False
    grey = np.nan_to_num(grey)
    return (grey - grey.min()) / max(1e-6, float(grey.max() - grey.min())) * 255.0, True


def read_part(spec: str):
    """(label, grey array, whether it could be read only in part) for a picture file, or for PAPER.pdf:PAGE:PICTURE."""
    parts = spec.rsplit(":", 2)
    if len(parts) == 3 and parts[0].lower().endswith(".pdf") and parts[1].isdigit() and parts[2].isdigit():
        pdf, page, index = pathlib.Path(parts[0]), int(parts[1]), int(parts[2])
        if not pdf.is_file():
            raise BoxError(f"no file {pdf}")
        return f"{pdf.name} page {page} picture {index}", *_pdf_picture(pdf, page, index)
    path = pathlib.Path(spec)
    if not path.is_file():
        raise BoxError(f"no file {path}")
    from PIL import Image
    with Image.open(path) as image:
        if image.mode.startswith("I;16"):
            return path.name, np.asarray(image, np.float32) / 257.0, False
        if image.mode in ("I", "F"):
            return path.name, *_known_scale(np.asarray(image, np.float32))
        if "A" in image.getbands() or "transparency" in image.info:  # shown on white, as a page shows it
            seen = image.convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", seen.size, "white"), seen)
        return path.name, np.asarray(image.convert("L"), np.float32), False


def read_box(text: str):
    if text.strip().lower() == "all":
        return None
    try:
        box = [int(round(float(v))) for v in text.split(",")]
    except ValueError:
        box = []
    if len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
        raise BoxError(f"box {text!r} must be X0,Y0,X1,Y1 with X0 < X1 and Y0 < Y1, or all")
    return box


def save_difference(path: pathlib.Path, p, q, result: dict) -> None:
    """The first part, the second part lined up, and their difference x3 (dark = differ), one under the other.
    Small parts are enlarged by repeating pixels, which adds no detail."""
    from PIL import Image, ImageDraw
    times = max(1, min(6, 600 // p.shape[1]))
    rows = [p, q, 255 - np.clip(np.abs(p - q) * 3 * SPREAD / max(float(p.std()), 1e-6), 0, 255)]
    rows = [np.repeat(np.repeat(np.clip(r, 0, 255), times, 0), times, 1).astype(np.uint8) for r in rows]
    h, w = rows[0].shape
    picture = Image.new("L", (max(w, 560) + 20, 3 * (h + 8) + 34), 255)
    note = (f"first, second lined up, difference x3 (dark = differ): {result['difference']} = {result['verdict']}"
            + (f"; enlarged {times}x by repeating pixels" if times > 1 else ""))
    ImageDraw.Draw(picture).text((10, 8), note, fill=0)
    for n, row in enumerate(rows):
        picture.paste(Image.fromarray(row), (10, 30 + n * (h + 8)))
    picture.save(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("first", help="picture file, or PAPER.pdf:PAGE:PICTURE")
    parser.add_argument("first_box", help="X0,Y0,X1,Y1 in pixels of that picture, or all")
    parser.add_argument("second", help="picture file, or PAPER.pdf:PAGE:PICTURE")
    parser.add_argument("second_box", help="X0,Y0,X1,Y1 in pixels of that picture, or all")
    parser.add_argument("--out", type=pathlib.Path, help="save the two parts and their difference here (PNG)")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    try:
        import PIL  # noqa: F401
    except ImportError:
        PIL = None  # noqa: N806
    if np is None or PIL is None:
        print("pixel_check: cannot run here: needs numpy and pillow. Compare the two parts by eye at the largest "
              "size you have and say so in the report. When you cannot see them, the pair stays open.", file=sys.stderr)
        return 2
    try:
        label_a, first, damaged_a = read_part(args.first)
        label_b, second, damaged_b = read_part(args.second)
        a = _cut(first, read_box(args.first_box))
        b = _cut(second, read_box(args.second_box))
        result, p, q = align(a, b)
    except (BoxError, OSError) as exc:
        print(f"pixel_check: {exc}", file=sys.stderr)
        return 2
    damaged = [label for label, yes in ((label_a, damaged_a), (label_b, damaged_b)) if yes]
    if damaged:
        result["verdict"], result["meaning"] = "unsure", MEANING["damaged"].format(" and ".join(dict.fromkeys(damaged)))
    result = {"first": label_a, "first_box": args.first_box, "second": label_b, "second_box": args.second_box,
              **result, "limits": LIMITS}
    if args.out and p is not None:
        save_difference(args.out, p, q, result)
    elif args.out:
        print(f"pixel_check: no difference picture was saved, so a file at {args.out} is from an earlier run.", file=sys.stderr)
    if args.json:
        print(json.dumps(result, indent=1))
        return 0
    if result["difference"] is None:
        print(f"{label_a} {args.first_box} and {label_b} {args.second_box}: unsure. {result['meaning']}")
    else:
        print(f"{label_a} {args.first_box} and {label_b} {args.second_box}: difference {result['difference']} of "
              f"255 = {result['verdict']}. {result['meaning']}")
        back = "" if result["turn"] == TURNS[0] else " after turning it back"
        print(("The second part shows the first part " if result["verdict"] == "same" else
               "The closest alignment tried, which is not a finding, has the second part ")
              + f"{result['turn']}. Second part resized{back} "
              f"{result['second_resized'][0]} x wide and {result['second_resized'][1]} x high, shifted "
              f"{result['shift']}, compared {result['compared']} pixels.")
    print("Limits: " + " ".join(LIMITS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
