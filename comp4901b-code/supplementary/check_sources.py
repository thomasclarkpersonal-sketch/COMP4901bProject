"""Compare the shipped test_visibility/*.py files with the frozen manifest hashes.

Usage (from comp4901b-code/):
    python3 supplementary/check_sources.py

The manifest runs/gemini/experiment.json records "sources_sha256": the SHA-256
of each source file's raw bytes at the time the experiment was frozen. This
script hashes every .py file in test_visibility/ twice: once as raw bytes and
once with CRLF line endings converted to LF. It prints a table and exits with
status 1 if any file differs from the manifest even after normalisation
(or if a file is missing on either side). Read-only; standard library only.
"""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "test_visibility"
MANIFEST = ROOT / "runs" / "gemini" / "experiment.json"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def compare():
    """Return a list of per-file dicts describing raw and normalised matches."""
    recorded = json.loads(MANIFEST.read_text(encoding="utf-8"))["sources_sha256"]
    local = {path.name: path for path in sorted(SOURCE_DIR.glob("*.py"))}
    rows = []
    for name in sorted(set(recorded) | set(local)):
        row = {"file": name, "manifest_sha256": recorded.get(name)}
        if name in local:
            raw = local[name].read_bytes()
            row["raw_sha256"] = sha256(raw)
            row["normalised_sha256"] = sha256(raw.replace(b"\r\n", b"\n"))
            row["has_crlf"] = b"\r\n" in raw
        else:
            row["raw_sha256"] = row["normalised_sha256"] = None
            row["has_crlf"] = None
        row["matches_raw"] = row["raw_sha256"] is not None and row["raw_sha256"] == row["manifest_sha256"]
        row["matches_normalised"] = (
            row["normalised_sha256"] is not None and row["normalised_sha256"] == row["manifest_sha256"]
        )
        rows.append(row)
    return rows


def main():
    rows = compare()
    print(f"Manifest: {MANIFEST.relative_to(ROOT)}")
    print(f"{'file':<14} {'CRLF?':<6} {'matches raw?':<13} {'matches CRLF->LF?':<18} local LF sha256 (first 12) / manifest (first 12)")
    for row in rows:
        local = (row["normalised_sha256"] or "missing")[:12]
        manifest = (row["manifest_sha256"] or "missing")[:12]
        print(f"{row['file']:<14} {str(row['has_crlf']):<6} {'yes' if row['matches_raw'] else 'no':<13} "
              f"{'yes' if row['matches_normalised'] else 'no':<18} {local} / {manifest}")
    differ = [row["file"] for row in rows if not row["matches_normalised"]]
    matched = len(rows) - len(differ)
    print(f"\n{matched} of {len(rows)} files match the manifest after CRLF->LF normalisation; "
          f"{sum(row['matches_raw'] for row in rows)} match as raw bytes.")
    if differ:
        print("Content differs from the frozen manifest: " + ", ".join(differ))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
