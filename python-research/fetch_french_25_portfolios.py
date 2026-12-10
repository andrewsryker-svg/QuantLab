#!/usr/bin/env python3
"""Fetch the French 25 size/book-to-market daily portfolio archive locally."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/25_Portfolios_5x5_Daily_TXT.zip"
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
ARCHIVE = DATA / "25_Portfolios_5x5_Daily_TXT.zip"
MANIFEST = DATA / "25_Portfolios_5x5_Daily.manifest.json"

def main():
    DATA.mkdir(exist_ok=True)
    with urlopen(Request(URL, headers={"User-Agent": "QuantLab educational research"}), timeout=60) as response:
        content = response.read()
    if not content.startswith(b"PK\x03\x04"):
        raise RuntimeError("Response was not a ZIP archive")
    ARCHIVE.write_bytes(content)
    manifest = {"source": "Kenneth R. French Data Library", "url": URL,
        "dataset": "25 Portfolios Formed on Size and Book-to-Market [Daily]",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "archive_file": ARCHIVE.name, "archive_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "units": "percent per day; values converted to decimal simple returns",
        "notes": ["Returns are value-weighted within 25 size/book-to-market portfolios.",
                  "This is a second dataset from the same provider, not an independent data vendor.",
                  "Raw archive remains local and ignored by Git; verify source terms before redistribution."]}
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Saved {ARCHIVE}\nSHA-256: {manifest['sha256']}\nManifest: {MANIFEST}")

if __name__ == "__main__":
    main()
