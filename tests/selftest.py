"""Check that an installation works from start to finish.

Reads tests/test_score.pdf (a short test score, tests/test_score.musicxml, engraved by MuseScore in
the Bravura font) the way the app reads a PDF from notation software, and tests/fur_elise.png (the
opening of Beethoven's Für Elise, engraved with Verovio) the way it reads a scan, and compares
every note name with the right one. Run by install.sh; you can also run it yourself:

    .venv/bin/python tests/selftest.py

Exit code 0: everything works. 1: something is broken. 2: works, but without Audiveris.
"""
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Every note in the image, right hand then left hand, bar by bar
RIGHT = "E D♯ | E D♯ E B D C | A C E A | B E G♯ B | C E E D♯ | E D♯ E B D C | A C E A | B E C B | A"
LEFT = "A E A | E E G♯ | A E A | A E A | E E G♯ | A E A"
EXPECTED = Counter(n for n in (RIGHT + " " + LEFT).split() if n != "|")
# Every note in the test score, viola, right hand, left hand, bar by bar
EXACT = ("C E G C | B D F G | A C♯ E A | F♯ A D C | B D E G♯ | A C♯ E A "
         "C D E F♯ | G F E♭ D | C E G B B♭ A | D F♯ F C♯ | B C C♯ D | E G♯ A A "
         "C G C G | B G B♭ G | A E A C♯ | D A F A | G B G♯ B | A E A A")
EXPECTED_EXACT = Counter(n for n in EXACT.split() if n != "|")
ALTER = {-2: "♭♭", -1: "♭", 0: "", 1: "♯", 2: "♯♯"}


def main():
    try:
        import app  # noqa: F401  the web app and the exact reader import cleanly
        import note_names
        import omr_label
        import pymupdf
    except Exception as e:
        print(f"FAILED: the app does not start: {e!r}")
        return 1

    found = Counter()
    try:
        for page in pymupdf.open(ROOT / "tests" / "test_score.pdf"):
            found.update("CDEFGAB"[n["letter"]] + ALTER[n["alter"]] for n in note_names.analyse_page(page)[0])
    except Exception as e:
        print(f"FAILED: reading the test PDF crashed: {e!r}")
        return 1
    if found != EXPECTED_EXACT:
        print(f"FAILED: {sum(found.values())} of {sum(EXPECTED_EXACT.values())} notes of the test PDF read, "
              f"missing {dict(EXPECTED_EXACT - found) or 'none'}, extra {dict(found - EXPECTED_EXACT) or 'none'}")
        return 1
    print(f"OK: all {sum(EXPECTED_EXACT.values())} notes of the test PDF named correctly")

    # the names must not depend on how big the music is printed
    src = pymupdf.open(ROOT / "tests" / "test_score.pdf")
    for scale in (0.5, 0.65, 0.8, 1.5, 1.9):
        found = Counter()
        for page in src:
            doc = pymupdf.open()
            sized = doc.new_page(width=page.rect.width * scale, height=page.rect.height * scale)
            sized.show_pdf_page(sized.rect, src, page.number)
            found.update("CDEFGAB"[n["letter"]] + ALTER[n["alter"]] + "?" * n.get("uncertain", False)
                         for n in note_names.analyse_page(sized)[0])
        if found != EXPECTED_EXACT:
            print(f"FAILED: at {scale} times its size, the test PDF misses {dict(EXPECTED_EXACT - found) or 'none'}, "
                  f"extra {dict(found - EXPECTED_EXACT) or 'none'}")
            return 1
    print("OK: the same names at half to double the size")
    lilypond = note_names.FONT_PROFILES["Emmentaler"]
    for glyph, kind in {"clefs.G": "gclef", "clefs.F_change": "fclef", "clefs.C": "cclef", "clefs.C_change": "cclef",
                        "clefs.percussion": "percussionclef", "noteheads.s2": "notehead"}.items():
        if note_names.profile_kind(lilypond, glyph) != kind:
            print(f"FAILED: LilyPond's {glyph} is not read as {kind}")
            return 1

    # nor on what was read before: a page of small notes must not change how the next page is read
    import glyph_shapes
    xref, ext = next((f[0], f[1]) for f in src[0].get_fonts() if "Bravura" in f[3])
    data = src.extract_font(xref)[3]
    glyphs = {(gid, 2.8) for span in src[0].get_texttrace() if "Bravura" in span["font"] for _, gid, *_ in span["chars"]}
    before = glyph_shapes.classify_font(data, ext, glyphs, 4.0)
    glyph_shapes._programs.clear()
    glyph_shapes.classify_font(data, ext, glyphs, 2.8)
    if glyph_shapes.classify_font(data, ext, glyphs, 4.0) != before or "notehead" not in {k for k, *_ in before[0].values()}:
        print("FAILED: how a glyph is read depends on the pages before it")
        return 1
    print("OK: every page is read the same, whatever came before it")

    import test_cases
    if test_cases.main():
        return 1

    messages = []
    try:
        pages = omr_label.read_notes(ROOT / "tests" / "fur_elise.png", progress=messages.append)
    except Exception as e:
        print(f"FAILED: reading the test score crashed: {e!r}")
        return 1

    found = Counter("CDEFGAB"[n["letter"]] + ALTER[n["alter"]] for page in pages for n in page)
    if found != EXPECTED:
        missing, extra = EXPECTED - found, found - EXPECTED
        print(f"FAILED: {sum(found.values())} of {sum(EXPECTED.values())} notes read, "
              f"missing {dict(missing) or 'none'}, extra {dict(extra) or 'none'}")
        return 1
    print(f"OK: all {sum(EXPECTED.values())} notes of the test score named correctly")

    if "checking with Audiveris…" not in messages:
        print("Audiveris was not found, so scans are read without it")
        return 2
    skipped = [m for m in messages if m.startswith("Audiveris check skipped")]
    if skipped:
        print(f"Audiveris is installed but did not work: {skipped[0]}")
        return 2
    print("OK: Audiveris checked the test score")
    return 0


if __name__ == "__main__":
    sys.exit(main())
