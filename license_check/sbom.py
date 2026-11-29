"""Extract package URLs from SPDX and CycloneDX documents with lib4sbom."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from typing import List


def extract_purls(path: Path) -> List[str]:
    """Return unique PURLs in document order, without inventing coordinates."""
    content = path.read_text(encoding="utf-8-sig")
    if not content.strip():
        raise ValueError(f"SBOM is empty: {path}")

    try:
        from lib4sbom.exception import SBOMParserException
        from lib4sbom.parser import SBOMParser
    except ImportError as exc:
        raise ValueError(
            "SBOM support requires lib4sbom and Python 3.9+; install "
            "requirements-sbom.txt into the Python environment used by the extension"
        ) from exc

    parser = SBOMParser()
    try:
        # Detect from content, avoiding filename-dependent parser selection.
        # lib4sbom can print diagnostics; keep JSON stdout machine-readable.
        with contextlib.redirect_stdout(sys.stderr):
            parser.parse_string(content)
    except SBOMParserException as exc:
        raise ValueError(f"could not parse SBOM {path}: {exc}") from exc

    purls = []
    missing = 0
    for package in parser.get_packages():
        candidates = []
        for reference in package.get("externalreference", []):
            if len(reference) == 3 and reference[1] == "purl":
                candidates.append(reference[2])
        if not candidates:
            missing += 1
        for purl in candidates:
            if not isinstance(purl, str) or not purl.strip():
                raise ValueError(f"SBOM {path} contains an empty or non-string PURL")
            purls.append(purl)

    if not purls:
        raise ValueError(f"no package PURLs found in SBOM {path}")
    if missing:
        print(
            f"warning: {missing} SBOM package(s) have no PURL and cannot be checked",
            file=sys.stderr,
        )
    return list(dict.fromkeys(purls))
