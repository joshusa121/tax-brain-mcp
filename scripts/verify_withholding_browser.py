"""Capture public Aside browser evidence with redaction before disk writes.

Usage: uv run python scripts/verify_withholding_browser.py LABEL JAVASCRIPT
Does not start an Aside agent or change browser/global configuration.
"""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.redact_evidence import Redactor

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    label, code = sys.argv[1:]
    if Path(label).name != label:
        raise ValueError('label must be a filename')
    result = subprocess.run([shutil.which('aside'), 'repl', code], capture_output=True,
                            encoding='utf-8', errors='replace', timeout=150)
    text = Redactor().text(result.stdout + '\n' + result.stderr)
    (ROOT / 'docs/verify/v0.2-independent' / (label + '.txt')).write_text(text, encoding='utf-8')
    print(text)
    raise SystemExit(result.returncode)
