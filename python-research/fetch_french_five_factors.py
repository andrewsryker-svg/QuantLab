#!/usr/bin/env python3
"""Fetch the official daily Fama/French five-factor archive and provenance."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

URL = ("https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
       "F-F_Research_Data_5_Factors_2x3_daily_TXT.zip")
ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ARCHIVE = DATA_DIR / "F-F_Research_Data_5_Factors_2x3_daily_TXT.zip"
MANIFEST = DATA_DIR / "F-F_Research_Data_5_Factors_2x3_daily.manifest.json"


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    request = Request(URL, headers={"User-Agent": "QuantLab educational research"})
    with urlopen(request, timeout=60) as response:
        if response.status != 200:
            raise RuntimeError("Dataset server returned HTTP %s" % response.status)
        content = response.read()
    if not content.startswith(b"PK\x03\x04"):
        raise RuntimeError("Response is not a ZIP archive; refusing to save as data")
    ARCHIVE.write_bytes(content)
    manifest = {
        "source": "Kenneth R. French Data Library",
        "url": URL,
        "dataset": "Fama/French 5 Factors (2x3) [Daily]",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "archive_file": ARCHIVE.name,
        "archive_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "schema": ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"],
        "format": "ZIP containing whitespace-delimited text",
        "units": "percent per day; divide by 100 for decimal returns",
        "notes": [
            "This is a distinct five-factor daily archive; the three-factor archive does not contain RMW or CMA.",
            "The source may revise historical observations; SHA-256 identifies this snapshot.",
            "Raw data is local and ignored by Git; verify source terms before redistribution.",
        ],
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Saved %s" % ARCHIVE)
    print("SHA-256: %s" % manifest["sha256"])
    print("Manifest: %s" % MANIFEST)


if __name__ == "__main__":
    main()
