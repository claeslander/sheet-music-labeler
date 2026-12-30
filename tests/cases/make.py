"""Engraves the test scores of cases_list.py as PDFs, small and normal: make.py /path/to/lilypond. Only needed after changing a case."""
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from cases_list import CASES  # noqa: E402

for name, (music, _, _) in CASES.items():
    for size in (11, 20):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.ly").write_text(f'\\version "2.24.0"\n#(set-global-staff-size {size})\n#(set! paper-alist (cons \'("t" . (cons (* 150 mm) (* 120 mm))) paper-alist))\n'
                                         f'\\paper {{ #(set-paper-size "t") indent = 0 tagline = ##f ragged-right = ##f }}\n{music}\n')
            subprocess.run([sys.argv[1], "-s", "-dno-point-and-click", "-o", str(HERE / f"{name}_{size}"), f"{tmp}/a.ly"], check=True)
