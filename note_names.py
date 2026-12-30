"""Write note names (C, D, E♭, F♯, ... or Do, Re, Mi, ...) next to every note of a score PDF.

Works on PDFs exported from notation software, where every musical symbol is a font
glyph with an exact position, so the result is exact rather than a guess. Scanned
scores (images) need OMR instead, see omr_label.py.

Usage: python note_names.py input.pdf [output.pdf] [--style letters|solfege] [--color red|blue|green|black]
"""
import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

import pymupdf

import glyph_shapes

# Glyph meanings of some music fonts: Aloisen (the font in rachman_op3_1.pdf) and LilyPond's Emmentaler.
# Any other font is read by the shapes of its glyphs (see music_glyphs).
FONT_PROFILES = {
    "Aloisen": {
        "noteheads": set("t|AYZI"),  # filled, half, whole, flagged eighths/sixteenths
        "accidentals": {'"': -1, "!": +1, "#": 0, "%": -2},
        "treble": "Ä",
        "bass": "Å",
        "dot": "«",
    },
    # LilyPond's font. A PDF embeds a subset of it whose character codes differ per file, so its
    # glyphs are matched by name, read from the embedded font itself. LilyPond before 2.12
    # names accidentals by their alteration in quarter tones.
    "Emmentaler": {
        "glyph_names": True,
        "noteheads": {"noteheads.s0", "noteheads.s1", "noteheads.s2", "noteheads.sM1"},
        "accidentals": {"accidentals.flat": -1, "accidentals.sharp": +1, "accidentals.natural": 0,
                        "accidentals.flatflat": -2, "accidentals.doublesharp": +2,
                        "accidentals.M2": -1, "accidentals.-2": -1, "accidentals.2": +1,
                        "accidentals.0": 0, "accidentals.M4": -2, "accidentals.-4": -2,
                        "accidentals.4": +2},
        "treble": {"clefs.G", "clefs.G_change"},
        "bass": {"clefs.F", "clefs.F_change"},
        "cclef": {"clefs.C", "clefs.C_change"},
        "percussion": {"clefs.percussion", "clefs.percussion_change"},
        "tab": {"clefs.tab", "clefs.tab_change"},
        "dot": "dots.dot",
        "head_w": 0.325,  # notehead width per point of glyph size
    },
}

LETTERS = ["C", "D", "E", "F", "G", "A", "B"]
SOLFEGE = ["Do", "Re", "Mi", "Fa", "Sol", "La", "Si"]
COLORS = {"red": (0.78, 0.08, 0.12), "blue": (0.05, 0.3, 0.75), "black": (0, 0, 0)}


def color_rgb(color):
    """A colour name from COLORS, or a hex colour like "#1a7f37", as PyMuPDF wants it."""
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", color or "")
    if m:
        return tuple(int(m.group(1)[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return COLORS.get(color, COLORS["red"])


def color_arg(color):
    """argparse check for --color."""
    if color in COLORS or re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
        return color
    raise argparse.ArgumentTypeError(f"use {', '.join(COLORS)} or a hex colour like #1a7f37")

# diatonic step of the bottom staff line, counted from C0 (C0=0, D0=1, ...)
BOTTOM_LINE = {"treble": 4 * 7 + 2, "bass": 2 * 7 + 4}  # E4, G2

# The symbols we read, in every font: noteheads ("note" is a notehead with its stem, as one
# glyph), accidentals, clefs and augmentation dots
NOTEHEADS = {"notehead", "note"}
ACCIDENTALS = {"doubleflat": -2, "flat": -1, "natural": 0, "sharp": 1, "doublesharp": 2}
CLEF_REF = {"gclef": 4 * 7 + 4, "fclef": 3 * 7 + 3, "cclef": 4 * 7}  # G4, F3, C4: the pitch on the clef's line
CLEFS = {*CLEF_REF, "percussionclef", "tabclef"}  # notes after the last two get no name
# Fonts not worth reading by shape: text fonts, and the text-symbol fonts of notation programs
# (tempo marks, dynamics)
TEXT_FONT = re.compile(r"Text|Times|Arial|Helvetica|Century|C059|DejaVu|Liberation|Nimbus|FreeS|Edwin|Georgia|"
                       r"Garamond|Palatino|Calibri|Cambria|Verdana|Courier|TeXGyre|^LM|^CM[A-Z]|Bitstream|Segoe|"
                       r"Bookman|Baskerville|Book Antiqua|Minion|Myriad|Gentium|Linux|Academico|Campania", re.I)

# Fonts with real ♭ and ♯ signs, tried in order (Linux, macOS, Windows).
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSansCondensed-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/seguisym.ttf",
]


def find_label_font():
    """First installed font that has ♭ and ♯, or None to fall back to PyMuPDF's built-in Helvetica."""
    for path in FONT_CANDIDATES:
        if Path(path).is_file():
            font = pymupdf.Font(fontfile=path)
            if font.has_glyph(ord("♭")) and font.has_glyph(ord("♯")):
                return path
    return None


LABEL_FONT = find_label_font()
# Helvetica has no ♭/♯, so write them as b and # there
ACC_TEXT = ({-2: "♭♭", -1: "♭", 0: "", 1: "♯", 2: "♯♯"} if LABEL_FONT
            else {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"})
CHECK_COLOR = (0.9, 0.42, 0.0)  # orange: "not sure, please check"
NOTEHEAD_W = 6.0 / 20  # notehead width per point of glyph size


class UnsupportedPDF(Exception):
    pass


def drawings(page):
    """The page's vector drawings, read once per page (several steps need them)."""
    if not hasattr(page, "_drawings"):
        page._drawings = page.get_drawings()
    return page._drawings


def staff_segments(page, scale=1):
    """Horizontal strokes that may be (part of) a staff line, as (y, length, stroke width): lines
    drawn as strokes, or thin filled shapes. The edges of thicker filled shapes (beams) don't count.

    Some programs draw each staff line in one piece, others (MuseScore) one piece per bar;
    short ones are ledger lines. scale: how big the music is, 1 for staff lines about 5 points apart.
    """
    out = []
    for d in drawings(page):
        if "s" in d["type"]:
            out += [(round(it[1].y, 1), abs(it[1].x - it[2].x), d.get("width") or 0) for it in d["items"]
                    if it[0] == "l" and abs(it[1].y - it[2].y) < 0.1 and abs(it[1].x - it[2].x) > 25 * scale]
        elif d["rect"].height < 1.5 * scale and d["rect"].width > 25 * scale and all(it[0] in ("l", "re", "qu") for it in d["items"]):
            # a thin filled rectangle (not a tie or slur, which are curves)
            out.append((round((d["rect"].y0 + d["rect"].y1) / 2, 1), d["rect"].width, d["rect"].height))
    return out


def find_staves(page):
    """The staves on the page, however big or small the music is printed (see staves_at)."""
    size = lambda staves: sorted(st["sp"] for st in staves)[len(staves) // 2] / 5 if staves else 1
    staves = staves_at(page, 1)
    if not staves or not 0.7 < size(staves) < 1.6:
        # Music of an unusual size, of which some staves may be missed or read a line too high: look at that
        # size too, and take what finds most staves, or else what fits their size best.
        tried = [(staves_at(page, scale), scale) for scale in (0.5, 1, 2)]
        staves = max(tried, key=lambda t: (len(t[0]), -max(size(t[0]) / t[1], t[1] / size(t[0]))))[0]
    return staves


def staves_at(page, scale):
    """Staves as dicts with the y of the top/bottom line and the line spacing: five evenly spaced
    long horizontal lines (a hairpin or slur level with a staff line doesn't break that)."""
    length = defaultdict(float)
    for y, n, _ in staff_segments(page, scale):
        length[y] += n
    # long enough (a short final system too), and not next to a much longer line (a hairpin drawn
    # as strokes along a staff line); lines closer than half a point are one line drawn twice
    cand = [y for y, n in length.items() if n > 50 * scale
            and not any(abs(z - y) < 2.6 * scale and length[z] > 3 * n for z in length)]
    ys = []
    for y in sorted(cand):
        if ys and y - ys[-1] < 0.6 * scale:
            ys[-1] = max(ys[-1], y, key=length.get)
        else:
            ys.append(y)
    # the last staff can run off the page, so that only four of its lines are left
    if len(ys) > 3:
        sp = (ys[-1] - ys[-4]) / 3
        if (2 * scale < sp < 15 * scale and ys[-1] + sp > page.rect.height - 1 and all(abs(ys[k] - ys[-1] - (k + 1) * sp) < 0.1 * sp for k in (-3, -2))
                and not any(abs(y - ys[-4] + sp) < 0.15 * sp for y in ys)):
            ys.append(ys[-1] + sp)
            length[ys[-1]] = length[ys[-2]]
    # Any five evenly spaced lines about as long as each other, whatever lies between them (the ends of a
    # hairpin, a row of ledger lines). Of overlapping ones the longest lines win, then the most even ones.
    found = []
    for i, top in enumerate(ys):
        for bottom in ys[i + 4:]:
            sp = (bottom - top) / 4
            if sp >= 15 * scale:
                break
            if sp <= 2 * scale:
                continue
            five = [min(ys[i:], key=lambda y: abs(y - top - k * sp)) for k in range(5)]
            off = max(abs(y - top - k * sp) for k, y in enumerate(five))
            gaps = [q - p for p, q in zip(five, five[1:])]
            short, long_ = min(length[y] for y in five), max(length[y] for y in five)
            if max(gaps) - min(gaps) < 0.15 * sp and short > 0.5 * long_:
                found.append((-round(short), off, top, bottom, sp))
    staves = []
    for _, _, top, bottom, sp in sorted(found):
        if all(bottom < st["top"] or top > st["bottom"] for st in staves):
            staves.append({"top": top, "bottom": bottom, "sp": sp})
    staves.sort(key=lambda st: st["top"])
    return staves


def edge_test(staves):
    """A test whether a height is that of the top or bottom line of a staff (within a fifth of its spaces)."""
    edges = [(y, max(0.2 * st["sp"], 0.5)) for st in staves for y in (st["top"], st["bottom"])]
    return lambda y: any(abs(y - e) < near for e, near in edges)


def find_barlines(page, staves, heads=()):
    """Barlines as (x, y_top, y_bottom): thin filled rectangles or vertical strokes that start
    and end on a staff's outer lines. A stem can do that too (LilyPond draws stems as rectangles,
    Finale and MuseScore as strokes as thick as their barlines), but it has a notehead at an end:
    so a line that is not thicker than the staff lines counts only without one.

    A barline is known by the staff it crosses, not by a length in points: staves can be any size."""
    sp = min((st["sp"] for st in staves), default=5)
    # the stroke width of the staff lines themselves (filled shapes such as beams count 0)
    on_staff = lambda y: any(st["top"] - 0.5 <= y <= st["bottom"] + 0.5 for st in staves)
    widths = sorted(w for y, _, w in staff_segments(page, sp / 5) if w and on_staff(y))
    staff_w = widths[len(widths) // 2] if widths else 0
    on_edge = edge_test(staves)
    crosses = lambda y0, y1: (on_edge(y0) and on_edge(y1)
                              and any(y0 < st["top"] + 0.3 * st["sp"] and y1 > st["bottom"] - 0.3 * st["sp"] for st in staves))
    stem = lambda x, y0, y1: any(h["x"] - 1 <= x <= h["x"] + h["w"] + 1
                                 and min(abs(h["y"] - y0), abs(h["y"] - y1)) < 0.75 * sp for h in heads)
    out = []
    for d in drawings(page):
        for it in d["items"]:
            if it[0] == "re" and it[1].width < 0.75 * sp and crosses(it[1].y0, it[1].y1):
                x, y0, y1, w = it[1].x0, it[1].y0, it[1].y1, it[1].width
            elif (it[0] == "l" and abs(it[1].x - it[2].x) < 0.02 * sp
                  and crosses(*sorted((it[1].y, it[2].y)))):
                x, y0, y1, w = it[1].x, min(it[1].y, it[2].y), max(it[1].y, it[2].y), d.get("width") or 0
            else:
                continue
            if (staff_w and w > 1.3 * staff_w) or (heads and not stem(x, y0, y1)):
                out.append((x, y0, y1))
    return [b for b in out if not stem_beside_staves(b, out, staves, heads)]


def stem_beside_staves(line, lines, staves, heads):
    """Whether a line across one staff is a stem after all, one that happens to end near both outer lines: it runs along a notehead,
    and the other staff of the system has no bar line there."""
    x, y0, y1 = line
    crossed = lambda b, st: b[1] < st["top"] + 0.3 * st["sp"] and b[2] > st["bottom"] - 0.3 * st["sp"]
    own = [k for k, st in enumerate(staves) if crossed(line, st)]
    if len(own) != 1:
        return False
    k, sp = own[0], staves[own[0]]["sp"]
    if not any(h["x"] - 0.3 * sp < x < h["x"] + h["w"] + 0.3 * sp and y0 - 0.5 * sp < h["y"] < y1 + 0.5 * sp for h in heads):
        return False
    for a in (k - 1, k):  # with the staff above, with the staff below
        if not 0 <= a < len(staves) - 1:
            continue
        joins = [b[0] for b in lines if b[1] < staves[a]["bottom"] + 0.3 * sp and b[2] > staves[a + 1]["top"] - 0.3 * sp]
        other = staves[a if a != k else a + 1]
        if joins and not any(abs(b[0] - x) < 0.3 * sp and crossed(b, other) for b in lines) and not any(abs(j - x) < 0.3 * sp for j in joins):
            return True
    return False


def cff_index(b, p):
    """The entries of a CFF INDEX starting at byte p, and the offset just after it."""
    n = int.from_bytes(b[p:p + 2], "big")
    if n == 0:
        return [], p + 2
    size = b[p + 2]
    offs = [int.from_bytes(b[p + 3 + i * size:p + 3 + (i + 1) * size], "big") for i in range(n + 1)]
    base = p + 2 + (n + 1) * size
    return [b[base + offs[i]:base + offs[i + 1]] for i in range(n)], base + offs[-1]


def cff_top_dict(d):
    """The integer operands of a CFF Top DICT, per operator."""
    out, args, i = {}, [], 0
    while i < len(d):
        b0 = d[i]
        if b0 <= 21:  # operator (12 starts a two-byte one)
            op, i = (1200 + d[i + 1], i + 2) if b0 == 12 else (b0, i + 1)
            out[op], args = args, []
        elif b0 == 28:
            args.append(int.from_bytes(d[i + 1:i + 3], "big", signed=True))
            i += 3
        elif b0 == 29:
            args.append(int.from_bytes(d[i + 1:i + 5], "big", signed=True))
            i += 5
        elif b0 == 30:  # real number: skip its nibbles up to the end marker
            i += 1
            while d[i] & 0x0F != 0x0F and d[i] >> 4 != 0x0F:
                i += 1
            args.append(0)
            i += 1
        elif b0 <= 246:
            args.append(b0 - 139)
            i += 1
        elif b0 <= 250:
            args.append((b0 - 247) * 256 + d[i + 1] + 108)
            i += 2
        else:
            args.append(-(b0 - 251) * 256 - d[i + 1] - 108)
            i += 2
    return out


def cff_glyph_names(b):
    """Glyph names of an embedded CFF font, indexed by glyph id ([] if they can't be read).

    Only custom names are needed (standard ones such as "period" come back as None)."""
    try:
        _, p = cff_index(b, b[2])  # header, font names
        tops, p = cff_index(b, p)
        strings, _ = cff_index(b, p)
        top = cff_top_dict(tops[0])
        count = len(cff_index(b, top[17][0])[0])  # CharStrings: one per glyph
        charset = top.get(15, [0])[0]
        if charset <= 2:  # a predefined charset: standard names only
            return []
        sid = lambda s: strings[s - 391].decode("latin-1") if s >= 391 else None
        names, fmt, q = [".notdef"], b[charset], charset + 1
        while len(names) < count:
            first = int.from_bytes(b[q:q + 2], "big")
            if fmt == 0:
                names.append(sid(first))
                q += 2
                continue
            left = b[q + 2] if fmt == 1 else int.from_bytes(b[q + 2:q + 4], "big")
            names += [sid(first + k) for k in range(left + 1)]
            q += 3 if fmt == 1 else 4
        return names[:count]
    except (IndexError, KeyError):
        return []


def font_profile(fontname):
    return next((FONT_PROFILES[f] for f in FONT_PROFILES if f in fontname), None)


ENCODINGS = {"MacRomanEncoding": "mac_roman", "WinAnsiEncoding": "cp1252"}


def font_unicodes(doc, xref):
    """What a font can produce, as a test (unicode, gid) -> bool, read from its ToUnicode map or
    its encoding; None when that can't be told. For a Type0 font with the Identity encoding the
    character code is the glyph id, so the pair itself must be in the map."""
    obj = doc.xref_object(xref)
    tu = re.search(r"/ToUnicode (\d+) 0 R", obj)
    if tu:
        cmap = doc.xref_stream(int(tu.group(1))).decode("latin-1", "replace")
        codes = {}
        for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
            for c, u in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                codes[int(c, 16)] = chr(int(u[:4], 16))
        for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
            for lo, hi, u in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                for i in range(int(hi, 16) - int(lo, 16) + 1):
                    codes[int(lo, 16) + i] = chr(int(u[:4], 16) + i)
        if "/Identity-H" in obj:
            return lambda u, gid: codes.get(gid) == u
        produced = set(codes.values())
        return lambda u, gid: u in produced
    enc = re.search(r"/Encoding /(\w+)", obj)
    first, last = re.search(r"/FirstChar (\d+)", obj), re.search(r"/LastChar (\d+)", obj)
    if enc and enc.group(1) in ENCODINGS and first and last:
        codes = bytes(range(int(first.group(1)), int(last.group(1)) + 1))
        produced = set(codes.decode(ENCODINGS[enc.group(1)], "replace"))
        return lambda u, gid: u in produced
    return None


def profile_kind(prof, g):
    """What a glyph of a known font is: notehead, sharp, gclef, dot, ... or None."""
    if g in prof["noteheads"]:
        return "notehead"
    if g in prof["accidentals"]:
        return next(k for k, v in ACCIDENTALS.items() if v == prof["accidentals"][g])
    if g in prof["treble"]:
        return "gclef"
    if g in prof["bass"]:
        return "fclef"
    for name, kind in (("cclef", "cclef"), ("percussion", "percussionclef"), ("tab", "tabclef")):
        if g in prof.get(name, ()):
            return kind
    return "dot" if g == prof["dot"] else None


def music_glyphs(page, staves):
    """The music symbols on the page, as dicts: kind "g" (notehead, sharp, gclef, dot, ...),
    position of the symbol's reference point (x, y), font size, right edge x1 and width w.

    Fonts in FONT_PROFILES are read with their profile. Any other font embedded in the PDF is
    read by the shapes of its glyphs (glyph_shapes.py), when it looks like a music font."""
    # Fonts by name without the subset prefix. The text layer only names a span's font, and a
    # PDF can embed one font as several subsets under the same name: then each character goes
    # to the subset that can produce it, or else to the biggest one.
    fonts = defaultdict(list)
    for xref, ext, _, basefont, *_ in page.get_fonts():
        fonts[re.sub(r"-Identity-[HV]$", "", basefont.split("+")[-1])].append((xref, ext))
    names = {name: cff_glyph_names(page.parent.extract_font(subsets[0][0])[3]) for name, subsets in fonts.items()
             if (font_profile(name) or {}).get("glyph_names") and subsets[0][1] == "cff"}
    out, unknown, equals = [], defaultdict(list), []
    for span in page.get_texttrace():
        equals += [(origin[1], bbox[0], bbox[2]) for code, _, origin, bbox in span["chars"] if code == ord("=")]
        name = span["font"].split("+")[-1]  # some writers name fonts "CIDFont+F1"
        prof = font_profile(name)
        if prof is None:
            if name in fonts and not TEXT_FONT.search(name):
                unknown[name].append(span)
            continue
        by_name = names.get(name, []) if prof.get("glyph_names") else None
        for code, gid, origin, bbox in span["chars"]:
            if by_name is None:
                g = chr(code)
            elif 0 <= gid < len(by_name) and by_name[gid]:
                g = by_name[gid]
            else:
                continue
            kind = profile_kind(prof, g)
            if kind:
                out.append({"g": kind, "x": origin[0], "y": origin[1], "size": span["size"], "x1": bbox[2],
                            "w": prof.get("head_w", NOTEHEAD_W) * span["size"]})
    if not out and not unknown and not page.get_fonts():
        out = path_glyphs(page, staves)
    out = without_tempo_marks(out, equals)  # only LilyPond draws them with the noteheads of the music
    for name, spans in unknown.items():
        subsets = [(xref, ext) for xref, ext in fonts[name] if ext != "n/a"]  # n/a: Type3, no font program
        if not subsets:
            continue
        if len(subsets) == 1:
            out += shape_glyphs(page, subsets[0], [(span, ch) for span in spans for ch in span["chars"]], staves)
            continue
        sizes = {xref: len(page.parent.extract_font(xref)[3]) for xref, _ in subsets}
        can = {xref: font_unicodes(page.parent, xref) for xref, _ in subsets}
        chars = defaultdict(list)
        for span in spans:
            for ch in span["chars"]:
                fit = [(xref, ext) for xref, ext in subsets if can[xref] is None or can[xref](chr(ch[0]), ch[1])]
                chars[max(fit or subsets, key=lambda s: sizes[s[0]])].append((span, ch))
        for subset, uses in chars.items():
            out += shape_glyphs(page, subset, uses, staves)
    return out


def without_tempo_marks(glyphs, equals):
    """The glyphs without the notes of a tempo mark (a note = 120) or of a rule for the rhythm (two notes = a triplet)."""
    drop = set()
    heads = [g for g in glyphs if g["g"] in NOTEHEADS] if equals else []
    for y, x0, x1 in equals:
        near = [h for h in heads if abs(h["y"] - y) < 0.8 * h["w"] and 0 < x0 - h["x"] < 5 * h["w"]]
        if not near:
            continue
        height = max(near, key=lambda h: h["x"])["y"]
        line = [h for h in heads if abs(h["y"] - height) < 0.1 * h["w"]]  # the notes of the sign all stand at one height
        for at, side in ((x0, [h for h in line if h["x"] < x0]), (x1, [h for h in line if h["x"] > x1])):
            for h in sorted(side, key=lambda h: abs(h["x"] - at)):  # from the sign outwards, as long as they stand close
                if abs(h["x"] - at) > 5 * h["w"]:
                    break
                drop.add(id(h))
                at = h["x"]
    return [g for g in glyphs if id(g) not in drop]


def path_glyphs(page, staves):
    """The music symbols of a page that draws them as shapes instead of with a font."""
    sp = sorted(s["sp"] for s in staves)[len(staves) // 2]
    out = []
    for kind, x, y, (x0, y0, x1, y1) in glyph_shapes.classify_drawings(drawings(page), sp):
        # a font draws a normal notehead about one staff space high, at font size 4 staff spaces
        size = 4 * sp * (min(1.0, (y1 - y0) / sp / 1.05) if kind == "notehead" else 1)
        out.append({"g": kind, "x": x, "y": y, "size": size, "x1": x1, "w": x1 - x0, "top": y0, "bottom": y1})
    return out


def shape_glyphs(page, font, uses, staves):
    """The music symbols drawn in a font we have no profile for, recognised by their shapes.
    uses: (span, character) pairs."""
    xref, ext = font
    # each glyph, at each size it is drawn at (font size / staff space)
    ratio = lambda span, origin: round(span["size"] / staves[nearest_staff(staves, origin[1])]["sp"], 1)
    pairs = {(gid, ratio(span, origin)) for span, (_, gid, origin, _) in uses}
    sizes = [ratio(span, origin) for span, (_, gid, origin, _) in uses]
    main = max(set(sizes), key=sizes.count)  # the size most of it is drawn at
    classes, music = glyph_shapes.classify_font(page.parent.extract_font(xref)[3], ext, pairs, main)
    if music < 0.5 and not {kind for kind, *_ in classes.values()} & CLEFS:
        return []  # a text font: the odd letter may look like a symbol
    out = []
    for span, (_, gid, origin, _) in uses:
        if (gid, ratio(span, origin)) in classes:
            size = span["size"]
            kind, dx, dy, w, (bx0, by0, bx1, by1), guess = classes[(gid, ratio(span, origin))]
            x = origin[0] + dx * size
            # other glyphs of a music font are kept as "unknown", with their ink box: an unknown
            # glyph where a line's clef belongs is read as a clef by its size and place
            out.append({"g": kind or "unknown", "x": x, "y": origin[1] + dy * size, "size": size,
                        "x1": x + w * size, "w": NOTEHEAD_W * size if kind == "note" else w * size,
                        "top": origin[1] - by1 * size, "bottom": origin[1] - by0 * size, "guess": guess})
    # a notehead with stem in one glyph is how some fonts draw notes, but also the note of a
    # tempo mark: count it only when the font uses it for many notes
    if sum(g["g"] == "note" for g in out) < 5:
        out = [g for g in out if g["g"] != "note"]
    return out


def nearest_staff(staves, y):
    return min(range(len(staves)), key=lambda i: abs(y - (staves[i]["top"] + staves[i]["bottom"]) / 2))


def step_of(staff, y):
    """Half-spaces above the bottom line (0 = bottom line, 1 = first space, ...)."""
    return round((staff["bottom"] - y) / (staff["sp"] / 2))


SHARP_ORDER = [3, 0, 4, 1, 5, 2, 6]  # F C G D A E B; flats go the other way


def in_key_order(signs):
    """Whether (letter, alter) signs read as a key signature: groups of one kind of sign, each
    a stretch of the standard order (naturals cancel any part of the old key), and never both
    sharps and flats."""
    if len({alter for _, alter in signs if alter}) > 1 or any(abs(alter) > 1 for _, alter in signs):
        return False
    i = 0
    while i < len(signs):
        j = i
        while j < len(signs) and signs[j][1] == signs[i][1]:
            j += 1
        letters = [letter for letter, _ in signs[i:j]]
        orders = [SHARP_ORDER, SHARP_ORDER[::-1]] if signs[i][1] == 0 else \
                 [SHARP_ORDER if signs[i][1] > 0 else SHARP_ORDER[::-1]]
        if not any(o[k:k + len(letters)] == letters for o in orders for k in range(8 - len(letters))):
            return False
        i = j
    return True


def opens_key(signs):
    """Whether the signs are a whole key signature: in order, and from the first sharp (F) or flat (B) on."""
    first = next(((letter, alter) for letter, alter in signs if alter), None)
    return first in ((SHARP_ORDER[0], 1), (SHARP_ORDER[-1], -1)) and in_key_order(signs)


def clef_bottom(staff, clef):
    """Diatonic step of the staff's bottom line after this clef (None after a percussion or tab
    clef). The clef's reference point sits on the line it names: G4, F3 or C4."""
    if clef["g"] not in CLEF_REF:
        return None
    line = step_of(staff, clef["y"])
    if line not in (0, 2, 4, 6, 8):  # not on a line of this staff: the usual position
        line = {"gclef": 2, "fclef": 6, "cclef": 4}[clef["g"]]
    return CLEF_REF[clef["g"]] - line


def clef_by_shape(staff, glyphs):
    """A clef at the start of a line that wasn't recognised by its shape (a font in an unusual
    style): the clef it resembles most, if a big enough glyph, or else told by its size and place.
    A treble clef sticks out above and below the staff, an alto or tenor clef is about as tall as
    the staff, a bass clef fills its upper part."""
    sp = staff["sp"]
    for g in sorted(glyphs, key=lambda g: g["x"]):
        h = (g["bottom"] - g["top"]) / sp
        above, below = (staff["top"] - g["top"]) / sp, (g["bottom"] - staff["bottom"]) / sp  # sticks out
        if g.get("guess") in CLEF_REF and h >= 2.3:
            line = 2 * round((staff["bottom"] - (g["top"] + g["bottom"]) / 2) / sp)  # the line at its middle
            line = {"gclef": 2, "fclef": 6}.get(g["guess"], line)
            return {"g": g["guess"], "x": g["x"], "y": staff["bottom"] - line * sp / 2, "size": g["size"]}
        if h >= 5 and above > 0.5 and below > 0.5:
            return {"g": "gclef", "x": g["x"], "y": staff["bottom"] - sp, "size": g["size"]}
        if 3.3 <= h < 5 and above > -0.6 and below > -0.6:
            line = 2 * round((staff["bottom"] - (g["top"] + g["bottom"]) / 2) / sp)  # the line at its middle
            return {"g": "cclef", "x": g["x"], "y": staff["bottom"] - line * sp / 2, "size": g["size"]}
        if 2.3 <= h < 4.2 and above > -0.7 and below < -0.3:
            return {"g": "fclef", "x": g["x"], "y": staff["bottom"] - 3 * sp, "size": g["size"]}
    return None


def own_note(sign, heads, staff):
    """Whether a note stands on the line or space of this sign, right after it: a key signature keeps a distance."""
    return any(0 < h["x"] - sign["x"] < 2 * staff["sp"] and step_of(staff, h["y"]) == step_of(staff, sign["y"]) for h in heads)


def key_changes(items, heads, staff, expected=lambda sign, bottom: False):
    """Ids of the signs of key signatures in the middle of a line (after a barline, or even
    in the middle of a bar).

    That is a run of two or more signs about a space apart, in key signature order, unless each
    of them sits on a note of the first chord after it (then they are that chord's accidentals).
    expected(sign, bottom line of the clef): whether a sign is known to belong to the key."""
    out, sp, bottom, run = set(), staff["sp"], None, []
    for g in items + [None]:
        # on the staff: the sign above or below an ornament belongs to the ornament
        is_acc = g is not None and g["g"] in ACCIDENTALS and bottom is not None and -1 <= step_of(staff, g["y"]) <= 10
        # a natural that takes back a sign of the run is the accidental of the first note
        takes_back = is_acc and g["g"] == "natural" and any(ACCIDENTALS[a["g"]] and (step_of(staff, a["y"]) - step_of(staff, g["y"])) % 7 == 0 for a in run)
        if is_acc and run and not takes_back and 0.3 * sp < g["x"] - run[-1]["x"] < 1.8 * sp:
            run.append(g)
            continue
        while len(run) > 1 and heads and run[-1]["x"] < heads[0]["x"] and own_note(run[-1], heads, staff) and not expected(run[-1], bottom):
            run.pop()  # the accidental of the first note, next in the order of the key signature before it
        signs = [((bottom + step_of(staff, a["y"])) % 7, ACCIDENTALS[a["g"]]) for a in run]
        if len(run) >= 2 and in_key_order(signs):
            after = [h for h in heads if h["x"] > run[-1]["x"]]
            first = min((h["x"] for h in after), default=0)
            chord = {step_of(staff, h["y"]) for h in after if h["x"] - first < 2 * sp}
            if not all(step_of(staff, a["y"]) in chord for a in run):
                out |= {id(a) for a in run}
        run = [g] if is_acc else []
        if g is not None and g["g"] in CLEFS:
            bottom = clef_bottom(staff, g)
    return out


def ledger_lines(page, sp=5):
    """Short horizontal strokes (or thin filled rectangles) that may be ledger lines: (y, x0, x1).
    sp: the space between two staff lines, which sets how long and thick they can be."""
    out = []
    fits = lambda w: 0.6 * sp < w < 6 * sp
    for d in drawings(page):
        for it in d["items"]:
            if it[0] == "l" and "s" in d["type"] and abs(it[1].y - it[2].y) < 0.1 and fits(abs(it[1].x - it[2].x)):
                out.append((it[1].y, min(it[1].x, it[2].x), max(it[1].x, it[2].x)))
            elif it[0] == "re" and ("f" in d["type"] or it[1].height < 0.1) and it[1].height < 0.3 * sp and fits(it[1].width):  # LilyPond 2.11 draws the outline of a flat box
                out.append(((it[1].y0 + it[1].y1) / 2, it[1].x0, it[1].x1))
    return out


def stem_mates(page, heads, g, sp):
    """The other noteheads on the stem of g."""
    beside = lambda h, x: min(abs(h["x"] - x), abs(h["x"] + h["w"] - x)) < 0.25 * sp
    mates = []
    for d in drawings(page):
        for it in d["items"]:
            if it[0] == "l" and abs(it[1].x - it[2].x) < 0.1: x, top, bottom = it[1].x, *sorted((it[1].y, it[2].y))
            elif it[0] == "re" and it[1].width < 0.4 * sp: x, top, bottom = (it[1].x0 + it[1].x1) / 2, it[1].y0, it[1].y1
            else: continue
            on = lambda h: beside(h, x) and top - 0.5 * sp < h["y"] < bottom + 0.5 * sp
            if bottom - top > 2 * sp and on(g): mates += [h for h in heads if h is not g and on(h)]
    return mates


def staff_of(staves, ledgers, g, mates=lambda: ()):
    """The staff a notehead belongs to: the nearest, unless it lies between two staves and only
    the other one's ledger lines reach it (a left-hand note high above the bass staff).
    When those of both do, because their lines happen to be at the same heights, it goes to the staff that needs them all for this chord."""
    i = nearest_staff(staves, g["y"])
    st = staves[i]
    j = i + 1 if g["y"] > st["bottom"] else i - 1 if g["y"] < st["top"] else None
    if j is None or not 0 <= j < len(staves):
        return i
    x = g["x"] + g["w"] / 2

    def reached(s):  # all ledger lines from the staff s out to the note are there
        sp, below = s["sp"], g["y"] > s["bottom"]
        edge = s["bottom"] if below else s["top"]
        n = int(abs(g["y"] - edge) / sp + 0.25)
        return n >= 1 and all(any(abs(y - (edge + (k if below else -k) * sp)) < 0.3 * sp and x0 < x < x1
                                  for y, x0, x1 in ledgers) for k in range(1, n + 1))
    if not reached(staves[j]): return i
    if not reached(st): return j
    chord = [g["y"], *(h["y"] for h in mates())]
    inside = lambda s: any(s["top"] - 0.3 * s["sp"] < y < s["bottom"] + 0.3 * s["sp"] for y in chord)
    if inside(st) != inside(staves[j]): return j if inside(staves[j]) else i
    upper, lower = staves[min(i, j)], staves[max(i, j)]
    drawn = [y for y, x0, x1 in ledgers if x0 < x < x1 and upper["bottom"] + 0.5 * st["sp"] < y < lower["top"] - 0.5 * st["sp"]]
    # a staff has no reason for ledger lines beyond its farthest note
    spare = {min(i, j): len({round(y) for y in drawn if y > max(chord) + 0.3 * st["sp"]}), max(i, j): len({round(y) for y in drawn if y < min(chord) - 0.3 * st["sp"]})}
    return j if spare[j] < spare[i] else i


def find_ties(page, sp=5):
    """Flat curves that may be ties (or slurs), as (left x, left y, right x, right y): the tips
    of each curved path. Notation programs draw them as thin filled or stroked curves."""
    out = []
    for d in drawings(page):
        r = d["rect"]
        if r.width < 0.6 * sp or r.height > r.width / 2 or not any(it[0] == "c" for it in d["items"]):
            continue
        pts = [p for it in d["items"] if it[0] in ("c", "l") for p in it[1:]]
        left, right = min(pts, key=lambda p: p.x), max(pts, key=lambda p: p.x)
        out.append((left.x, left.y, right.x, right.y))
    return out


def find_systems(page, staves):
    """For each staff, its position in its system (0 = top staff). Staves in one system are
    joined by a vertical line at the start of the system."""
    on_edge = edge_test(staves)  # not the edge of the page, say
    sp = min((st["sp"] for st in staves), default=5)
    joins = [(y0, y1) for y0, y1 in
             ((it[1].y0, it[1].y1) if it[0] == "re" else sorted((it[1].y, it[2].y))
              for d in drawings(page) for it in d["items"]
              if (it[0] == "re" and it[1].width < 0.75 * sp and it[1].height > 6 * sp)
              or (it[0] == "l" and abs(it[1].x - it[2].x) < 0.02 * sp and abs(it[1].y - it[2].y) > 6 * sp))
             if on_edge(y0) and on_edge(y1)]
    pos = [0] * len(staves)
    for i in range(1, len(staves)):
        if any(y0 <= staves[i - 1]["bottom"] + 1 and y1 >= staves[i]["top"] - 1 for y0, y1 in joins):  # bridges the gap
            pos[i] = pos[i - 1] + 1
    return pos


def analyse_page(page, carry=None):
    """Return every note on the page: dict with staff, x, y, size, x1, letter (0-6), alter (-2..2).

    A bar can continue on the next line (and page): pass the same dict as carry for every
    page, in order, and accidentals still in force at a line break are kept in it."""
    staves = find_staves(page)
    glyphs = music_glyphs(page, staves) if staves else []
    if not any(g["g"] in NOTEHEADS for g in glyphs):
        return [], []
    carry = {} if carry is None else carry
    signs_out = carry.setdefault("signs", [])  # the clefs and keys, for whoever wants to write the music down
    bars = find_barlines(page, staves, [g for g in glyphs if g["g"] in NOTEHEADS])
    positions = find_systems(page, staves)
    usual_sp = sorted(st["sp"] for st in staves)[len(staves) // 2]
    ties = find_ties(page, usual_sp)
    # grace and cue notes, and the accidentals of ornaments, are smaller than the usual noteheads
    sizes = sorted(g["size"] for g in glyphs if g["g"] in NOTEHEADS)
    small = lambda g: g["size"] < 0.85 * sizes[len(sizes) // 2]
    unknown = [g for g in glyphs if g["g"] == "unknown"]
    glyphs = [g for g in glyphs if g["g"] != "unknown"]

    # two voices on one notehead can each print its accidental, exactly on top of each other: that is one sign
    printed = set()
    glyphs = [g for g in glyphs if g["g"] not in ACCIDENTALS
              or (sign := (g["g"], round(g["x"], 1), round(g["y"], 1))) not in printed and not printed.add(sign)]

    per_staff = [[] for _ in staves]
    ledgers = ledger_lines(page, usual_sp)
    for g in sorted(glyphs, key=lambda g: g["g"] not in NOTEHEADS):  # noteheads first
        if g["g"] in NOTEHEADS:
            g["staff"] = staff_of(staves, ledgers, g, lambda: stem_mates(page, [h for h in glyphs if h["g"] in NOTEHEADS], g, usual_sp))
        else:
            g["staff"] = nearest_staff(staves, g["y"])
            st = staves[g["staff"]]
            if g["g"] in CLEFS and not st["top"] - 2 * st["sp"] < g["y"] < st["bottom"] + 2 * st["sp"]:
                continue  # the clef of something we don't read as a staff (a tablature, say)
            if g["g"] in ACCIDENTALS:  # an accidental goes with the notehead to its right
                head = min((h for h in glyphs if h["g"] in NOTEHEADS and abs(h["y"] - g["y"]) < 0.2 * st["sp"]
                            and 0 < h["x"] - g["x"] < 6 * st["sp"]), key=lambda h: h["x"], default=None)
                if head:
                    g["staff"] = head["staff"]
        per_staff[g["staff"]].append(g)

    lines = []  # per staff: its barlines, and its noteheads
    for staff, items in zip(staves, per_staff):
        items.sort(key=lambda g: g["x"])
        lines.append((sorted(x for x, y0, y1 in bars if y0 <= staff["top"] + 1 and y1 >= staff["bottom"] - 1),
                      [g for g in items if g["g"] in NOTEHEADS]))
    # Music without barlines, as opposed to one long bar (a cadenza) on a page that has them, and to
    # lines of one bar each: those have their only barline after the last note.
    inside = any(heads[0]["x"] < x < heads[-1]["x"] for bar_xs, heads in lines if heads for x in bar_xs)
    closed = lambda bar_xs, heads: any(x > heads[-1]["x"] for x in bar_xs)

    notes = []
    for i, (staff, items, pos, (bar_xs, heads)) in enumerate(zip(staves, per_staff, positions, lines)):
        mine = [g for g in unknown if nearest_staff(staves, g["y"]) == i]
        if heads and not any(g["g"] in CLEFS and g["x"] < heads[0]["x"] for g in items):
            clef = clef_by_shape(staff, [g for g in mine if g["x"] < heads[0]["x"]])
            if clef:
                items.insert(0, clef)
        if heads:  # clef changes later in the line: a glyph on the staff that resembles a clef
            for g in mine:
                mid = (g["top"] + g["bottom"]) / 2
                if (g["x"] > heads[0]["x"] and g.get("guess") in CLEF_REF and staff["top"] < mid < staff["bottom"]
                        and g["bottom"] - g["top"] > 2 * staff["sp"] * g["size"] / sizes[len(sizes) // 2]):
                    clef = clef_by_shape(staff, [g])
                    if clef:
                        items.append(clef)
            items.sort(key=lambda g: g["x"])
        # a run of accidentals right after the clef that opens the line is a key signature, even
        # when its last sign happens to sit close to the first note. Not when the signs are out of
        # key signature order, or one has a note on its line/space within two spaces (a key
        # signature keeps over three): then they are the first chord's accidentals, as are
        # naturals alone (a key without sharps or flats prints nothing).
        runs, last, gap = [], None, 0
        for g in items:
            if g["g"] in CLEFS and not any(h["x"] < g["x"] for h in heads):
                last, gap = g["x"], 5 * staff["sp"]  # first sign: within a few spaces of the clef
                runs.append((clef_bottom(staff, g), []))
            elif (g["g"] in ACCIDENTALS and last is not None and 0 < g["x"] - last < gap
                  and not (g["g"] == "natural" and any((step_of(staff, o["y"]) - step_of(staff, g["y"])) % 7 == 0 for o in runs[-1][1]))):  # takes nothing back at once
                runs[-1][1].append(g)
                last, gap = g["x"], 1.6 * staff["sp"]  # next signs: about one space apart
            else:
                last = None
        on_note = lambda a: any(0 < h["x"] - a["x"] < 2 * staff["sp"]
                                and step_of(staff, h["y"]) == step_of(staff, a["y"]) for h in heads)
        signs = lambda bottom, run: [((bottom + step_of(staff, g["y"])) % 7, ACCIDENTALS[g["g"]])
                                     for g in run]
        # the accidentals of the first chord can stand so close behind the key signature that they seem to belong to it
        of_chord = lambda a: any(0 < h["x"] - a["x"] < 5 * staff["sp"] and step_of(staff, h["y"]) == step_of(staff, a["y"]) for h in heads)
        for bottom, run in runs:
            whole = list(run)
            while bottom is not None and len(whole) > 1 and not in_key_order(signs(bottom, whole)) and of_chord(whole[-1]):
                whole.pop()
            if len(whole) < len(run) and opens_key(signs(bottom, whole)) and not all(map(of_chord, whole)):
                run[:] = whole
        key_sig = {id(g) for bottom, run in runs if bottom is not None
                   if any(ACCIDENTALS[g["g"]] for g in run) and not any(map(on_note, run))
                   and in_key_order(signs(bottom, run))
                   for g in run}
        # A line can open with one clef and change to another before its first note. LilyPond then
        # prints the key signature where it belongs in the second clef: read it in that one.
        key_clef = {}  # id of a sign -> bottom line of the clef it is written in, if not the clef before it
        for (bottom, run), (following, _) in zip(runs, runs[1:]):
            if (any(ACCIDENTALS[g["g"]] for g in run) and None not in (bottom, following) and not any(map(on_note, run))
                    and not opens_key(signs(bottom, run)) and opens_key(signs(following, run))):
                key_clef.update({id(g): following for g in run})
        beside = [per_staff[k] for k in (i - 1, i + 1) if 0 <= k < len(staves) and positions[k] - pos == k - i]
        twin = lambda g: any(o["g"] == g["g"] and abs(o["x"] - g["x"]) < 0.3 * staff["sp"] for row in beside for o in row)
        # the same sign on the other staff, or in the key of the line before
        expected = lambda g, bottom: twin(g) or carry.get(("key", pos), {}).get((bottom + step_of(staff, g["y"])) % 7) == ACCIDENTALS[g["g"]]
        key_sig |= key_changes(items, heads, staff, expected) | key_clef.keys()

        # a sign on no note, somewhere after the first one, is a key signature of one sign only straight after a barline
        # (or anywhere far above or below the staff: that is the sign of an ornament)
        lost = lambda g: bool(heads) and not -1 <= step_of(staff, g["y"]) <= 10 and not own_note(g, heads, staff) or bool(heads) and g["x"] > heads[0]["x"] and not (
            0 <= step_of(staff, g["y"]) <= 9 and any(0 < g["x"] - x < 2.5 * staff["sp"] for x in bar_xs)
            and not any(0 < h["x"] - g["x"] < 2 * staff["sp"] for h in heads))

        # A key signature of one sign after a barline: it stands by itself, further from the first note than an
        # accidental does, and is the first sharp (F) or flat (B), or a natural that cancels one.
        # (or the other staff of the system has the same sign right above or below it, when the bar line is a dashed one)
        bottom, first = None, (SHARP_ORDER[0], SHARP_ORDER[-1])
        # a key often changes at a double bar line
        double_bar = lambda g: any(0.3 * staff["sp"] < b - a < 1.2 * staff["sp"] and 0 < g["x"] - b < 2.5 * staff["sp"] for a in bar_xs for b in bar_xs)
        # it belongs to a note on its line right after it, unless that note has a sign of its own
        of_note = lambda g, step: any(0 < h["x"] - g["x"] < 5 * staff["sp"] and step_of(staff, h["y"]) == step and not any(
            o["g"] in ACCIDENTALS and g["x"] < o["x"] < h["x"] and step_of(staff, o["y"]) == step for o in items) for h in heads)
        for g in items:
            if g["g"] in CLEFS:
                bottom = clef_bottom(staff, g)
            elif g["g"] in ACCIDENTALS and bottom is not None and heads and g["x"] > heads[0]["x"] and not small(g):
                step, alter = step_of(staff, g["y"]), ACCIDENTALS[g["g"]]
                if ((bottom + step) % 7 in {1: first[:1], -1: first[1:], 0: first}.get(alter, ()) and 0 <= step <= 9
                        and (any(0 < g["x"] - x < 2.5 * staff["sp"] for x in bar_xs) or twin(g))
                        and not any(0 < h["x"] - g["x"] < 2.5 * staff["sp"] for h in heads)
                        and (twin(g) and (double_bar(g) or not of_note(g, step)) and any(0 < g["x"] - x < 4.5 * staff["sp"] and not any(x < h["x"] < g["x"] for h in heads) for x in bar_xs) or not any(o is not g and o["g"] in ACCIDENTALS and abs(o["x"] - g["x"]) < 4 * staff["sp"] for o in items))):
                    key_sig.add(id(g))

        # attach each other accidental to the closest note to its right on the same line/space
        # that has none yet (two signs before two notes on one line, a ♮ and a ♭ in two voices,
        # go to them in order)
        for g in items:
            if g["g"] in ACCIDENTALS:
                g["step"] = step_of(staff, g["y"])
                if id(g) in key_sig:
                    g["note"] = None
                    continue
                # close by, or further off in a column of accidentals beside a chord, with no other note or barline in between
                nearest = min((h["x"] for h in heads if h["x"] > g["x"]), default=0)
                column = not any(g is o for _, run in runs for o in run) and any(o["g"] in ACCIDENTALS and o is not g and abs(o["x"] - g["x"]) < 3 * staff["sp"] and 0 < nearest - o["x"] < 8 * staff["sp"] for o in items)
                cands = [n for n in heads if (0 < n["x"] - g["x"] < 6 * staff["sp"]
                                              or column and 0 < n["x"] - g["x"] < 10 * staff["sp"] and n["x"] - nearest < 1.2 * n["w"]
                                              and not any(g["x"] < x < n["x"] for x in bar_xs))
                         and step_of(staff, n["y"]) == g["step"] and small(n) == small(g) and "acc" not in n
                         and not any(o["g"] in CLEFS and g["x"] + 0.7 * staff["sp"] < o["x"] < n["x"] for o in items)]
                g["note"] = min(cands, key=lambda n: n["x"]) if cands else None
                # a natural right before the sharp or flat of the same note takes one of two signs away: the second one counts
                if g["g"] == "natural" and cands and sum(n["x"] - g["note"]["x"] < 1.3 * n["w"] for n in cands) == 1 and any(
                        ACCIDENTALS.get(o["g"]) and step_of(staff, o["y"]) == g["step"] and 0 < o["x"] - g["x"] < 1.6 * staff["sp"]
                        and not any(g["x"] < h["x"] < o["x"] for h in heads) for o in items):
                    g["note"] = False
                if g["note"] is None and (small(g) or lost(g)):
                    g["note"] = False  # of an ornament, or of a note we did not match: it changes no key
                if g["note"]:
                    g["note"]["acc"] = ACCIDENTALS[g["g"]]
                    g["note"]["acc_x"] = g["x"]

        # Without barlines it is unclear how long an accidental lasts: to the end of the line,
        # or shorter (LilyPond hides barlines but still resets accidentals at them). It is kept
        # to the end of the line, but marked on notes other than one repeated straight after.
        barless = bool(heads) and not inside and not closed(bar_xs, heads)
        # the line's opening barline doesn't end a bar that continues from the line before
        bottom, key, key_sign = None, {}, None
        bar_i = sum(heads[0]["x"] > x for x in bar_xs) if heads else 0
        measure = dict(carry.get(pos, {}))
        chord_x, chord, prev_chord = None, {}, {}  # diatonic -> marked
        sp = staff["sp"]
        # A tie keeps a note's accidental into the next bar (and from the end of the line before).
        # It runs from just after one notehead to just before the next one on the same line/space.
        # In a chord with heads on both sides of the stem, it starts after the right ones and ends before the left ones.
        chord_end = lambda n: max(h["x"] + h["w"] for h in heads if 0 <= h["x"] - n["x"] < 1.2 * n["w"])
        reach = lambda t: (1.7 if abs(t[1] - t[3]) < 0.2 * sp and t[2] - t[0] < 10 * sp else 1.2) * sp  # a short level one can stay further away
        tie_from = lambda t, n: (n["x"] - 0.3 * sp <= t[0] <= chord_end(n) + 1.2 * sp
                                 and abs(t[1] - n["y"]) < reach(t))
        # and before the accidentals of the chord
        chord_start = lambda n: min(x for h in heads if abs(n["x"] - h["x"]) < 1.2 * n["w"] for x in (h["x"], h.get("acc_x", h["x"])))
        tie_to = lambda t, n: chord_start(n) - 1.5 * sp <= t[2] <= n["x"] + 0.85 * n["w"] and abs(t[3] - n["y"]) < reach(t)
        last_on = defaultdict(list)  # diatonic -> the notes on it so far
        tied_in = carry.get(("tie", pos), {})  # diatonic -> alteration tied over the line break
        for g in items:
            while bar_i < len(bar_xs) and bar_xs[bar_i] < g["x"]:
                measure = {}  # accidentals only last until the barline
                bar_i += 1
            if g["g"] in CLEFS:
                bottom = clef_bottom(staff, g)
                signs_out.append({"page": page.number, "staff": i, "x": g["x"], "clef": g["g"], "bottom": bottom})
            elif g["g"] in ACCIDENTALS and g["note"] is None and bottom is not None:
                # a free-standing accidental belongs to a key signature (applies to every octave). A new one takes the whole old one away
                if ACCIDENTALS[g["g"]] and id(g) in key_sig and not small(g) and (bottom + g["step"]) % 7 == SHARP_ORDER[0 if ACCIDENTALS[g["g"]] > 0 else -1] and not (key_sign and ACCIDENTALS[key_sign["g"]] and g["x"] - key_sign["x"] < 2.5 * sp):
                    key = {}
                key_sign = g
                key[(key_clef.get(id(g), bottom) + g["step"]) % 7] = ACCIDENTALS[g["g"]]
                signs_out.append({"page": page.number, "staff": i, "x": g["x"], "key": dict(key)})
            elif g["g"] in NOTEHEADS and bottom is not None:
                diatonic = bottom + step_of(staff, g["y"])
                if "acc" in g:
                    measure[diatonic] = g["acc"]
                if chord_x is None or g["x"] - chord_x > 0.5 * g["w"]:
                    chord_x, chord, prev_chord = g["x"], {}, chord
                g["letter"] = diatonic % 7
                g["alter"] = measure.get(diatonic, key.get(diatonic % 7, 0))
                if "acc" not in g and diatonic not in measure:
                    arriving = [t for t in ties if tie_to(t, g)]  # a slur can end at the same note
                    # from the last note on this line, or one before it when another voice has the same note in between
                    prev = next((n for n in last_on[diatonic][:-6:-1] if any(tie_from(t, n) for t in arriving)), None)
                    if prev:
                        g["alter"] = prev["alter"]
                    elif diatonic in tied_in and any(t[0] < heads[0]["x"] for t in arriving):
                        g["alter"] = tied_in[diatonic]
                last_on[diatonic].append(g)
                if barless and "acc" not in g and prev_chord.get(diatonic, True) \
                        and g["alter"] != key.get(diatonic % 7, 0):
                    g["uncertain"] = True
                chord[diatonic] = g.get("uncertain", False)
                g["pitch"] = diatonic
                g["small"] = small(g)
                notes.append(g)
        carry[("key", pos)] = key
        # notes tied over the end of the line
        leaving = [t for t in ties if t[2] > heads[-1]["x"] + heads[-1]["w"]] if heads else []
        carry[("tie", pos)] = {d: n["alter"] for d, on in last_on.items()
                               for n in [next((n for n in on[-1:] if any(tie_from(t, n) for t in leaving)), None)] if n}
        # a line with no barline after its last note ends in the middle of a bar
        if heads and not barless and (not bar_xs or bar_xs[-1] < heads[-1]["x"]):
            carry[pos] = measure
        else:
            carry.pop(pos, None)
    dots = [g for g in glyphs if g["g"] == "dot"]
    return notes, dots


def chords(notes):
    """Group noteheads on the same staff that sit (almost) on top of each other.

    Heads moved aside sit one head width apart (a whole column of them up to about 1.16);
    consecutive notes, even when LilyPond spaces them tightly, about 1.24 or more."""
    groups = []
    for n in sorted(notes, key=lambda n: (n["staff"], n["x"])):
        g = groups[-1] if groups else None
        same_chord = (g and g[0]["staff"] == n["staff"]
                      and n["x"] - g[-1]["x"] < 1.2 * n["w"] and n["x"] - g[0]["x"] < 2.2 * n["w"])
        if same_chord:
            g.append(n)
        else:
            groups.append([n])
    return groups


def layout(notes, dots, fontsize, names):
    """Place a label to the right of each chord, one per notehead, without overlaps.

    A note may carry its own "fs" (font size) and an "uncertain" flag (drawn orange).
    """
    labels = []
    for chord in chords(notes):
        w = chord[0]["w"]
        fs = chord[0].get("fs", fontsize) * (0.75 if chord[0]["small"] else 1)
        right = max(n["x"] + n["w"] for n in chord)
        ys = [n["y"] for n in chord]
        for d in dots:  # augmentation dots sit right of the chord: put the label after them
            if (d["staff"] == chord[0]["staff"] and 0 <= d["x"] - right < 0.8 * w
                    and min(ys) - 0.7 * w < d["y"] < max(ys) + 0.7 * w):
                right = max(right, d["x1"])
        x = right + 0.13 * w
        # one label per pitch, top to bottom; spread them so they never overlap
        seen, items = set(), []
        for n in sorted(chord, key=lambda n: n["y"]):
            text = names[n["letter"]] + ACC_TEXT[n["alter"]]
            if (n["pitch"], text) in seen:
                continue
            seen.add((n["pitch"], text))
            items.append([n["y"], text, n.get("uncertain", False)])
        gap = fs * 0.92
        for i in range(1, len(items)):
            items[i][0] = max(items[i][0], items[i - 1][0] + gap)
        shift = (sum(n["y"] for n in chord) / len(chord)) - (sum(i[0] for i in items) / len(items))
        for y, text, uncertain in items:
            labels.append((x, y + shift, text, fs, uncertain))
    return labels


def label_fontname(page):
    """Make the label font available on the page and return the name to draw with."""
    if LABEL_FONT is None:
        return "helv"
    page.insert_font(fontname="lbl", fontfile=LABEL_FONT)
    return "lbl"


def draw_labels(page, labels, rgb, edits=None):
    """Draw labels with a soft white backdrop so they stay legible over stems and beams.

    `edits` maps a label's index on the page to the text typed in the app instead (empty: no
    label); an edited label counts as checked, so it is never orange. Returns, per label, its
    box, text, whether it is still orange and whether it was edited.
    """
    edits = edits or {}
    font = pymupdf.Font(fontfile=LABEL_FONT) if LABEL_FONT else pymupdf.Font("helv")
    boxes = []
    for i, (x, y, text, fs, uncertain) in enumerate(labels):
        if i in edits:
            text, uncertain = edits[i], False
            if not LABEL_FONT:
                text = text.replace("♯", "#").replace("♭", "b")
        w = font.text_length(text, fs)
        rect = pymupdf.Rect(x - 0.06 * fs, y - fs * 0.45, x + w + 0.06 * fs, y + fs * 0.42)
        boxes.append((rect, text, uncertain, i in edits, x, y, fs))
    shape = page.new_shape()
    for rect, text, *_ in boxes:
        if text:
            shape.draw_rect(rect)
    shape.finish(fill=(1, 1, 1), color=None, fill_opacity=0.82)
    shape.commit()
    # all labels in one go (one insert_text per label is slow on long scores); a Shape, unlike a
    # TextWriter, also gets the place right on pages whose visible part is cropped
    fontname = label_fontname(page)
    shape = page.new_shape()
    for _, text, uncertain, _, x, y, fs in boxes:
        if text:
            shape.insert_text((x, y + fs * 0.36), text, fontname=fontname, fontsize=fs,
                              color=CHECK_COLOR if uncertain else rgb)
    shape.commit()
    return [b[:4] for b in boxes]


def checked(labels, edits):
    """How many orange labels were edited in the app, and so are no longer in doubt."""
    return sum(1 for i in edits if i < len(labels) and labels[i][4])


def fraction(page, rect):
    """A box on the page as fractions of the visible page, as the app places it."""
    r, b = page.rect, rect * page.rotation_matrix
    return [round((b.x0 - r.x0) / r.width, 5), round((b.y0 - r.y0) / r.height, 5),
            round((b.x1 - r.x0) / r.width, 5), round((b.y1 - r.y0) / r.height, 5)]


def label_boxes(page, boxes):
    """Labels as the app shows them: box (see fraction()), text, orange, edited.

    A label with no text (removed in the app) keeps a small box so it can be given one again."""
    out = []
    for rect, text, uncertain, edited in boxes:
        if not text:
            rect = pymupdf.Rect(rect.x0, rect.y0, rect.x0 + rect.height * 0.8, rect.y1)
        out.append(fraction(page, rect) + [text, uncertain, edited])
    return out


def draw_legend(page, count):
    """One line at the top of the first page explaining the orange marks. Returns its box."""
    fontname = label_fontname(page)
    text = f"Orange = not sure, please check ({count} note{'s' if count != 1 else ''})"
    x, y, fs = page.rect.x0 + 24, page.rect.y0 + 16, 7
    page.insert_text((x, y), text, fontname=fontname, fontsize=fs, color=CHECK_COLOR)
    font = pymupdf.Font(fontfile=LABEL_FONT) if LABEL_FONT else pymupdf.Font("helv")
    return pymupdf.Rect(x - 2, y - fs, x + font.text_length(text, fs) + 2, y + fs * 0.35)


def normal_size(doc):
    """Pages far bigger than paper (macOS "Print to PDF" can make them five times A4), drawn at
    A4 width: the thresholds in points that tell staff lines and stems from other shapes assume
    a page of paper size."""
    if all(p.rect.width < 1200 for p in doc):
        return doc
    out = pymupdf.open()
    for p in doc:
        f = 595 / p.rect.width if p.rect.width >= 1200 else 1
        page = out.new_page(width=p.rect.width * f, height=p.rect.height * f)
        page.show_pdf_page(page.rect, doc, p.number)
    return out


def annotate(src, dst, style="letters", color="red", fontsize=5.4, edits=None, labels=None, legend=True):
    """Label every page of `src` into `dst`. Returns (notes, notes still marked orange).

    `edits` holds the labels changed in the app, {page number: {label index: text}}; when
    `labels` is a dict, it gets "pages", each page's labels as label_boxes() gives them, and
    "legend", where the line explaining the orange marks is (None without one). `legend=False`
    leaves that line out."""
    edits = edits or {}
    doc = pymupdf.open(src)
    if doc.needs_pass:
        raise UnsupportedPDF("this PDF needs a password to open")
    doc = normal_size(doc)
    names = SOLFEGE if style == "solfege" else LETTERS
    rgb = color_rgb(color)
    total, unsure, carry = 0, 0, {}
    for page in doc:
        notes, dots = analyse_page(page, carry)
        boxes = []
        if notes:
            total += len(notes)
            labelled, changed = layout(notes, dots, fontsize, names), edits.get(page.number, {})
            boxes = draw_labels(page, labelled, rgb, changed)
            unsure += sum(n.get("uncertain", False) for n in notes) - checked(labelled, changed)
        if labels is not None:
            labels.setdefault("pages", []).append(label_boxes(page, boxes))
    if total == 0:
        raise UnsupportedPDF("no notes found: this is probably a scanned score, or a PDF that draws its "
                             "notes as shapes rather than with a music font")
    box = draw_legend(doc[0], unsure) if unsure and legend else None
    if labels is not None:
        labels["legend"] = box and fraction(doc[0], box)
    doc.save(dst, garbage=3, deflate=True)
    return total, unsure


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path, nargs="?")
    ap.add_argument("--style", choices=["letters", "solfege"], default="letters")
    ap.add_argument("--color", type=color_arg, default="red", help="red, blue, black or a hex colour like #1a7f37")
    ap.add_argument("--size", type=float, default=5.4, help="label font size in points")
    a = ap.parse_args()
    out = a.output or a.input.with_name(a.input.stem + "_note_names.pdf")
    try:
        n, unsure = annotate(a.input, out, a.style, a.color, a.size)
    except UnsupportedPDF as e:
        sys.exit(f"Cannot label {a.input}: {e}")
    print(f"{n} notes labelled" + (f", {unsure} marked orange to check" if unsure else "") + f" -> {out}")


if __name__ == "__main__":
    main()
