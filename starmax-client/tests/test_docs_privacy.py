"""#43: the published docs and pages carry no device address, and the capability matrix names all
four surfaces. A watch MAC is personal data (README "Privacy & clean-room rules")."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
# Obvious placeholders only: the all-letters example and the documented synthetic static MAC.
PLACEHOLDERS = {"AA:BB:CC:DD:EE:FF", "F4:4E:FD:00:00:01"}


def _published():
    files = [ROOT / "README.md", ROOT / "starmax-client" / "README.md"]
    files += sorted((ROOT / "site").glob("*.html")) + sorted((ROOT / "docs").glob("*.md"))
    return [f for f in files if f.exists()]


def test_no_device_address_in_published_docs():
    hits = [(str(f.relative_to(ROOT)), m) for f in _published()
            for m in MAC.findall(f.read_text(encoding="utf-8")) if m.upper() not in PLACEHOLDERS]
    assert hits == [], hits


def test_capability_matrix_names_all_four_surfaces():
    site = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for text in (site, readme):
        for surface in ("Stock app", "CLI", "Gadgetbridge", "HA + nodes"):
            assert surface in text, surface
    assert "In flight" in site and "⏳" in readme            # in-flight is distinct from done
