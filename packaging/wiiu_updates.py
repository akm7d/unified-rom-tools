"""Make romtools/wiiu_updates_data.py, the list of Wii U updates ROM Verifier compares with, from the title database at
https://wiiubrew.org/wiki/Title_database. Run by hand before a release, if the page changed:

    python3 packaging/wiiu_updates.py saved-page.html

Save the page from a browser first: the site asks programs to stay out of its raw and API addresses (robots.txt), so
nothing here downloads it. Only title IDs and version numbers are taken.
"""
import html
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "romtools" / "wiiu_updates_data.py"
MIN_TITLES = 350                # fewer: the page's layout changed


def parse(page: str) -> tuple[dict[str, list[int]], str]:
    """({update title ID: versions}, the date the page was last edited)."""
    out: dict[str, list[int]] = {}
    for row in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", " ", c)).strip()
                 for c in re.findall(r"<t[hd][^>]*>(.*?)(?=<t[hd]|</tr>)", row, re.S)]
        if len(cells) != 6 or not re.fullmatch(r"0005000E-[0-9A-Fa-f]{8}", cells[0]):
            continue
        if "dev" in cells[5].lower():               # test titles that were never released
            continue
        versions = sorted({int(v) for v in re.findall(r"\bv(\d+)\b", cells[3])})
        if versions:
            out[cells[0].replace("-", "").upper()] = versions
    edited = re.search(r"last edited on (\d+ \w+ \d{4})", page)
    return dict(sorted(out.items())), edited[1] if edited else ""


def main() -> None:
    titles, edited = parse(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if len(titles) < MIN_TITLES or not edited:
        sys.exit(f"only {len(titles)} titles found (edited: {edited or 'unknown'}): has the page's layout changed?")
    lines = [f'    "{t}": {tuple(v)!r},' for t, v in titles.items()]
    OUT.write_text('"""Wii U updates: title ID -> known versions. Made by packaging/wiiu_updates.py from\n'
                   'https://wiiubrew.org/wiki/Title_database - don\'t edit by hand."""\n\n'
                   f'AS_OF = "{edited}"\n\nVERSIONS = {{\n' + "\n".join(lines) + "\n}\n", encoding="utf-8")
    print(f"{len(titles)} titles, page edited {edited} -> {OUT}")


if __name__ == "__main__":
    main()
