"""Write scripts/ocha_icons.py from a clone of UN-OCHA/humanitarian-icons-2026-BDU: for each icon
used, its viewBox and its shapes, without the file's own fill (the page's CSS colours them).

    git clone https://github.com/UN-OCHA/humanitarian-icons-2026-BDU /tmp/icons
    python3 scripts/make_ocha_icons.py /tmp/icons scripts/ocha_icons.py
"""
import pathlib, re, sys, subprocess
src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
USED = ["Drought", "Flood", "Cyclone", "Epidemic", "Document", "Financing", "Partnership", "Cash-transfer",
        "People-covered", "People-reached"]
rows = []
for n in USED:
    s = (src / "svg" / f"{n}.svg").read_text()
    vb = re.search(r'viewBox="([^"]+)"', s).group(1)
    shapes = re.findall(r"<(?:path|circle|rect|polygon|ellipse|line|polyline)\b[^>]*/>", s)
    assert shapes and "transform=" not in s and "<use" not in s, n
    assert len(shapes) == len(re.findall(r"<(?:path|circle|rect|polygon|ellipse|line|polyline)\b", s)), n
    inner = "".join(re.sub(r'\s+(?:class|style|fill)="[^"]*"', "", x) for x in shapes).replace('"', "'")
    assert '"' not in inner and "\\" not in inner
    rows.append(f'    "{n}": ("{vb}", "{inner}"),')
out.write_text(f'''"""OCHA Humanitarian Icons used on the site (D262): the hazards on the map and the key figures.

Source: https://github.com/UN-OCHA/humanitarian-icons-2026-BDU (svg/<name>.svg) at commit
{commit}.
Licence: CC BY 4.0, credit to OCHA (the site's accessibility page and the README give the credit).
Each entry is the icon's viewBox and its shapes as drawn by OCHA, unchanged; the file's own colour
(#009edb, set in a <style>) is left out so that the page's CSS colours the icon: UN blue beside a
key figure, white inside a map pin. Written by scripts/make_ocha_icons.py, never edited by hand.
"""

ICONS = {{
{chr(10).join(rows)}
}}


def svg(name, cls="", attrs=""):
    """The icon as an inline <svg>, hidden from screen readers (the text beside it names it)."""
    vb, inner = ICONS[name]
    c = f" class='{{cls}}'" if cls else ""
    return f"<svg viewBox='{{vb}}'{{c}}{{attrs}} aria-hidden='true' focusable='false'>{{inner}}</svg>"
''')
print(commit, {n: len(r) for n, r in zip(USED, rows)})
