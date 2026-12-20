#!/usr/bin/env python3
"""Look up Open Library cover IDs for the books on the shelf.

Usage:
    python3 scripts/fetch_covers.py EXPORT.csv [--retry-missing] [--download]

Writes scripts/covers.json, mapping Goodreads Book Id to an Open Library
cover ID (or null when none was found). Books already in the file are
skipped, so it is safe to re-run after a new export. The page then shows
https://covers.openlibrary.org/b/id/<cover id>-M.jpg for each book.

Lookup order: the edition with the book's ISBN, then any edition of the
work with that ISBN, then a title and author search.

With --download, each cover is also saved as a small JPEG in
children-books/covers/<Book Id>.jpg (needs Pillow), and the page uses those
files instead of loading images from Open Library.
"""

import argparse
import io
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from build_children_books import SHELF, shelves

CACHE = Path(__file__).resolve().parent / "covers.json"
COVER_DIR = Path(__file__).resolve().parent.parent / "children-books" / "covers"
THUMB_WIDTH = 120  # shown at 60px, so sharp on high-density screens
UA = {"User-Agent": "cover-fetch-script/1.0"}
# Open Library cover IDs that aren't real covers (e.g. a publisher logo); never used.
BAD_COVERS = {14305380}


class Unavailable(Exception):
    """Open Library didn't answer after several tries."""


def get_json(url, tries=3):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code < 500 and e.code != 429:
                raise
            err = e
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            err = e
        finally:
            time.sleep(1)  # be polite to Open Library
        time.sleep(5 * (attempt + 1))
    raise Unavailable(f"{url}: {err}")


def first_cover(search):
    for doc in (search or {}).get("docs", []):
        if doc.get("cover_i") and doc["cover_i"] not in BAD_COVERS:
            return doc["cover_i"]
    return None


def lookup(row):
    isbns = [re.sub(r"[^0-9X]", "", row[k]) for k in ("ISBN13", "ISBN")]
    isbns = [i for i in isbns if i]
    for isbn in isbns:
        edition = get_json(f"https://openlibrary.org/isbn/{isbn}.json")
        covers = [c for c in (edition or {}).get("covers", []) if c and c > 0 and c not in BAD_COVERS]
        if covers:
            return covers[0], f"edition {isbn}"
    for isbn in isbns[:1]:
        cover = first_cover(get_json(
            f"https://openlibrary.org/search.json?isbn={isbn}&fields=cover_i&limit=5"))
        if cover:
            return cover, f"work {isbn}"
    title = re.sub(r"\s*\([^()]*\)$", "", row["Title"]).split(":")[0].strip()
    q = urllib.parse.urlencode({"title": title, "author": row["Author"], "fields": "cover_i", "limit": 5})
    cover = first_cover(get_json(f"https://openlibrary.org/search.json?{q}"))
    return (cover, "title search") if cover else (None, "not found")


def download(book_id, cover_id):
    """Save a resized copy of the cover; return True if the file exists afterwards."""
    from PIL import Image

    out = COVER_DIR / f"{book_id}.jpg"
    if out.exists():
        return True
    url = f"https://covers.openlibrary.org/b/id/{int(cover_id)}-M.jpg"
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"  download failed for {book_id}: {e}")
        return False
    finally:
        time.sleep(1)
    img = Image.open(io.BytesIO(data)).convert("RGB")
    if img.width < 10:  # Open Library's 1x1 placeholder
        return False
    if img.width > THUMB_WIDTH:
        img = img.resize((THUMB_WIDTH, round(img.height * THUMB_WIDTH / img.width)), Image.LANCZOS)
    COVER_DIR.mkdir(exist_ok=True)
    img.save(out, "JPEG", quality=80, optimize=True, progressive=True)
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("export")
    p.add_argument("--retry-missing", action="store_true", help="look up books cached as not found again")
    p.add_argument("--download", action="store_true", help="save resized covers in children-books/covers/")
    args = p.parse_args()
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    with open(args.export, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if SHELF in shelves(r)]
    for row in rows:
        bid = row["Book Id"]
        if bid in cache and (cache[bid] or not args.retry_missing):
            continue
        try:
            cover, how = lookup(row)
        except Unavailable as e:
            print(f"{'unavailable':>16}  {row['Title'][:60]}  ({e})")
            continue
        cache[bid] = cover
        print(f"{how:>16}  {row['Title'][:60]}")
        CACHE.write_text(json.dumps(dict(sorted(cache.items(), key=lambda kv: int(kv[0]))), indent=1) + "\n")
    found = sum(1 for r in rows if cache.get(r["Book Id"]))
    print(f"{found} of {len(rows)} books have a cover")
    if args.download:
        saved = sum(download(r["Book Id"], cache[r["Book Id"]]) for r in rows if cache.get(r["Book Id"]))
        print(f"{saved} of {found} covers saved in {COVER_DIR}")


if __name__ == "__main__":
    main()
