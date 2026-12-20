#!/usr/bin/env python3
"""Build children-books/index.html from a Goodreads library export.

Usage:
    python3 scripts/build_children_books.py EXPORT.csv --birthdate YYYY-MM-DD

The export comes from Goodreads: My Books -> Import and export -> Export Library.
Keep the CSV out of the repository (it is git-ignored): it holds the whole
library, including reviews and notes. The birthdate is used only to work out
ages and is not written to the page.
"""

import argparse
import csv
import html
import json
import re
from datetime import date
from pathlib import Path

SHELF = "_lola"
LEVELS = [  # (shelf, label), youngest first
    ("children", "Children's"),
    ("_middle-grade", "Middle grade"),
    ("_young-adult-13-18", "Young adult"),
]
OUT = Path(__file__).resolve().parent.parent / "children-books" / "index.html"
COVERS = Path(__file__).resolve().parent / "covers.json"  # from fetch_covers.py


# Birth year and month (no day, no names) of the readers the page highlights by default.
READERS = ["2016-12", "2012-12", "2021-06"]

HIGHLIGHT_SCRIPT = """    <script>
      // With a personal link (?born=YYYY-MM-DD), highlight the one book read when
      // my daughter was closest to the reader's age today, and scroll to it.
      // Without one, highlight one book for each reader in READERS (birth year and
      // month only). Ages are whole months, so no birthdate is exposed.
      var READERS = __READERS__;
      function closest(rows, months) {
        var best = null, bestDiff = Infinity;
        rows.forEach(function (tr) {
          var diff = Math.abs(+tr.dataset.ageMonths - months);
          if (diff < bestDiff) { best = tr; bestDiff = diff; }
        });
        return best;
      }
      function mark(tr, label) {
        tr.classList.add("your-book");
        var tag = document.createElement("span");
        tag.className = "your-book-tag";
        tag.textContent = label;
        tr.cells[1].appendChild(tag);
      }
      function highlightBook(born) {
        document.querySelectorAll("tr.your-book").forEach(function (tr) { tr.classList.remove("your-book"); });
        document.querySelectorAll(".your-book-tag").forEach(function (t) { t.remove(); });
        var m = /^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(born || "");
        var now = new Date();
        var rows = document.querySelectorAll("tr[data-age-months]");
        if (!m) {
          READERS.forEach(function (ym) {
            var p = ym.split("-");
            var months = (now.getFullYear() - p[0]) * 12 + (now.getMonth() + 1 - p[1]);
            var best = closest(rows, months);
            if (best) mark(best, "Age " + Math.floor(months / 12));
          });
          return null;
        }
        var months = (now.getFullYear() - m[1]) * 12 + (now.getMonth() + 1 - m[2]) - (now.getDate() < +m[3] ? 1 : 0);
        var best = closest(rows, months);
        if (!best) return null;
        mark(best, "Your age");
        best.scrollIntoView({ block: "center" });
        return best;
      }
      highlightBook(new URLSearchParams(location.search).get("born"));
    </script>
"""


def parse_date(value):
    y, m, d = (int(p) for p in value.split("/"))
    return date(y, m, d)


def age_on(birth, day):
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def months_on(birth, day):
    """Whole months of age: coarse on purpose, so the page can't reveal a birthdate."""
    return (day.year - birth.year) * 12 + day.month - birth.month - (day.day < birth.day)


def shelves(row):
    return [s.strip() for s in row["Bookshelves"].split(",") if s.strip()]


def title_html(title):
    """Italic title; a trailing series note like '(Harry Potter, #1)' stays upright."""
    m = re.match(r"^(.*?)\s*(\([^()]*#[^()]*\))$", title)
    main, series = (m.group(1), m.group(2)) if m else (title, "")
    out = f"<i>{html.escape(main)}</i>"
    if series:
        out += f' <span class="series">{html.escape(series)}</span>'
    return out


def load(path, birth):
    books = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            row_shelves = shelves(row)
            if SHELF not in row_shelves:
                continue
            logged = row["Date Read"] or row["Date Added"]
            when = parse_date(logged)
            rating = int(float(row["My Rating"] or 0))
            books.append({
                "id": row["Book Id"],
                "title": row["Title"].strip(),
                "author": row["Author"].strip(),
                "year": row["Original Publication Year"] or row["Year Published"],
                "level": " / ".join(label for s, label in LEVELS if s in row_shelves),
                "rating": rating,
                "when": when,
                "age": age_on(birth, when),
                "months": months_on(birth, when),
            })
    return books


def cover_html(book_id, cover_id, title):
    """Prefer the local thumbnail (fetch_covers.py --download); else Open Library."""
    alt = html.escape(f"Cover of {title}", quote=True)
    local = OUT.parent / "covers" / f"{book_id}.jpg"
    if local.exists():
        from PIL import Image

        with Image.open(local) as img:
            height = round(img.height * 60 / img.width)
        return (f'<img src="covers/{html.escape(book_id)}.jpg" alt="{alt}" '
                f'width="60" height="{height}" loading="lazy" />')
    if cover_id:
        return (f'<img src="https://covers.openlibrary.org/b/id/{int(cover_id)}-M.jpg" '
                f'alt="{alt}" width="60" loading="lazy" />')
    return ""


def render(books):
    covers = json.loads(COVERS.read_text()) if COVERS.exists() else {}
    ages = sorted({b["age"] for b in books})
    first = min(b["when"] for b in books).year
    last = max(b["when"] for b in books).year
    toc = "\n".join(
        f'        <li><a href="#age-{a}"><span class="tocnumber">{i}</span> Age {a}</a></li>'
        for i, a in enumerate(ages, 1)
    )
    toc += f'\n        <li><a href="#notes"><span class="tocnumber">{len(ages) + 1}</span> Notes</a></li>'

    sections = []
    for a in ages:
        group = sorted((b for b in books if b["age"] == a), key=lambda b: (b["when"], b["title"]))
        rows = []
        for b in group:
            stars = "★" * b["rating"] + "☆" * (5 - b["rating"]) if b["rating"] else ""
            label = f' aria-label="{b["rating"]} out of 5"' if b["rating"] else ""
            rows.append(
                f'          <tr data-age-months="{b["months"]}">'
                f'<td class="cover">{cover_html(b["id"], covers.get(b["id"]), b["title"])}</td>'
                f'<td><a href="https://www.goodreads.com/book/show/{html.escape(b["id"])}">{title_html(b["title"])}</a></td>'
                f'<td>{html.escape(b["author"])}</td>'
                f'<td class="num">{html.escape(b["year"])}</td>'
                f'<td>{html.escape(b["level"])}</td>'
                f'<td class="rating"{label}>{stars}</td>'
                "</tr>"
            )
        n = len(group)
        sections.append(f"""    <h2 id="age-{a}">Age {a}</h2>
    <p>{n} book{'s' if n != 1 else ''}.</p>
    <div class="table-wrap">
      <table class="wikitable">
        <thead>
          <tr><th class="c-cover">Cover</th><th class="c-title">Title</th><th class="c-author">Author</th><th class="c-year">Published</th><th class="c-level">Level</th><th class="c-rating">Rating</th></tr>
        </thead>
        <tbody>
{chr(10).join(rows)}
        </tbody>
      </table>
    </div>""")

    return f"""<!DOCTYPE html>
<!-- Generated by scripts/build_children_books.py from a Goodreads export. Edit the script, not this file. -->
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Children's books by age</title>
    <link
      rel="icon"
      href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>📚</text></svg>"
    />
    <style>
      body {{
        margin: 0;
        background: #fff;
        color: #202122;
        font-family: sans-serif;
        font-size: 16px;
        line-height: 1.6;
      }}
      main {{
        max-width: 960px;
        margin: 0 auto;
        padding: 1em 1.5em 3em;
      }}
      a {{ color: #36c; text-decoration: none; }}
      a:visited {{ color: #6b4ba1; }}
      a:hover {{ text-decoration: underline; }}
      h1, h2 {{
        font-family: "Linux Libertine", "Georgia", "Times", serif;
        font-weight: normal;
        line-height: 1.3;
        border-bottom: 1px solid #a2a9b1;
        margin: 1em 0 0.25em;
      }}
      h1 {{ font-size: 1.8em; margin-top: 0.5em; }}
      h2 {{ font-size: 1.5em; }}
      .toc {{
        display: inline-block;
        background: #f8f9fa;
        border: 1px solid #a2a9b1;
        padding: 0.5em 1.2em 0.6em;
        font-size: 0.875em;
        margin: 0.5em 0 1em;
      }}
      .toc-title {{ text-align: center; font-weight: bold; }}
      .toc ul {{ list-style: none; margin: 0.3em 0 0; padding: 0; }}
      .tocnumber {{ color: #202122; padding-right: 0.5em; }}
      .table-wrap {{ overflow-x: auto; }}
      .wikitable {{
        background: #f8f9fa;
        color: #202122;
        border: 1px solid #a2a9b1;
        border-collapse: collapse;
        margin: 0.5em 0 1em;
        font-size: 0.875em;
        width: 100%;
        min-width: 560px;
      }}
      .c-cover {{ width: 8%; }}
      .c-title {{ width: 35%; }}
      .c-author {{ width: 21%; }}
      .c-year {{ width: 10%; }}
      .c-level {{ width: 13%; }}
      .c-rating {{ width: 13%; }}
      .wikitable th, .wikitable td {{
        border: 1px solid #a2a9b1;
        padding: 0.2em 0.4em;
        vertical-align: top;
      }}
      .wikitable th {{ background: #eaecf0; text-align: center; }}
      .num {{ text-align: right; }}
      .cover {{ text-align: center; }}
      .cover img {{ display: block; margin: 0 auto; height: auto; }}
      .rating {{ white-space: nowrap; color: #72777d; }}
      .series {{ color: #54595d; }}
      .notes {{ font-size: 0.875em; }}
      h2 {{ scroll-margin-top: 1em; }}
      tr.your-book td {{ background: #eaf3ff; }}
      tr.your-book {{ outline: 3px solid #36c; outline-offset: -1px; }}
      .your-book-tag {{
        display: inline-block;
        margin-left: 0.4em;
        padding: 0 0.4em;
        background: #36c;
        color: #fff;
        font-size: 0.8em;
        font-style: normal;
        border-radius: 2px;
      }}
    </style>
  </head>
  <body>
    <main>
    <h1>Children's books by age</h1>
    <p>These are the books I read to my daughter when she was little, logged on Goodreads from {first} to {last}. They are grouped by how old she was when we read them, so you can find books for a child of a similar age. Each title links to its page on Goodreads.</p>
    <nav class="toc" aria-label="Contents">
      <div class="toc-title">Contents</div>
      <ul>
{toc}
      </ul>
    </nav>
{chr(10).join(sections)}
    <h2 id="notes">Notes</h2>
    <ul class="notes">
      <li>Ages are worked out from the date each book was logged as read. A few books read more than once appear only once, under the date Goodreads kept. The few with no read date are placed by the date they were added.</li>
      <li><b>Level</b> is the shelf I put the book on: Children's, Middle grade or Young adult. It is blank for books I didn't shelve that way.</li>
      <li>The highlighted books are the ones read at the age closest to each of my nieces' and nephew's ages today, to the nearest month.</li>
      <li>Covers are from <a href="https://openlibrary.org/">Open Library</a> and may show a different edition from the one we read.</li>
      <li><b>Rating</b> is my own, out of five stars, and is blank for books I didn't rate.</li>
    </ul>
    </main>
{HIGHLIGHT_SCRIPT.replace("__READERS__", json.dumps(READERS))}  </body>
</html>
"""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("export", help="Goodreads library export CSV")
    p.add_argument("--birthdate", required=True, help="YYYY-MM-DD")
    p.add_argument("--out", type=Path, default=OUT, help=f"output file (default {OUT})")
    args = p.parse_args()
    birth = date.fromisoformat(args.birthdate)
    books = load(args.export, birth)
    OUT.parent.mkdir(exist_ok=True)
    args.out.write_text(render(books), encoding="utf-8")
    print(f"Wrote {len(books)} books to {args.out}")


if __name__ == "__main__":
    main()
