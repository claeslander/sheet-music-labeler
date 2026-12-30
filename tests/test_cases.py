"""Reads the small scores of cases_list.py, engraved small and normal, at six print sizes: every name must be right.

    .venv/bin/python tests/test_cases.py"""
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import pymupdf  # noqa: E402

import note_names  # noqa: E402
from cases_list import CASES  # noqa: E402

ALTER = {-2: "♭♭", -1: "♭", 0: "", 1: "♯", 2: "♯♯"}


def read(pdf, scale=1):
    """The names on every page, read one after the other, and how many are in doubt."""
    found, doubt, carry, src = Counter(), 0, {}, pymupdf.open(pdf)
    for page in src:
        doc = pymupdf.open()
        sized = doc.new_page(width=page.rect.width * scale, height=page.rect.height * scale)
        sized.show_pdf_page(sized.rect, src, page.number)
        for n in note_names.analyse_page(sized, carry)[0]:
            found["CDEFGAB"[n["letter"]] + ALTER[n["alter"]]] += 1
            doubt += n.get("uncertain", False)
    return found, doubt


def main():
    wrong = checks = 0
    for name, (_, names, doubtful) in CASES.items():
        right = Counter(names.split())
        for size in (11, 20):
            for scale in (0.6, 0.8, 1, 1.3, 1.6, 1.9):
                found, doubt = read(HERE / "cases" / f"{name}_{size}.pdf", scale)
                checks += 1
                if found != right or doubt != doubtful:
                    wrong += 1
                    print(f"FAILED: {name}, staff {size}, {scale} times: missing {dict(right - found)}, extra {dict(found - right)}, {doubt} in doubt")
    print(f"{'FAILED' if wrong else 'OK'}: {checks - wrong} of {checks} readings of the small test scores are right")
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
