"""Read-only access to a page-text store (SQLite).

The store holds three tables (the format written by ``fulltext-search-api import``):

    books(book_id, title, author, period, year, edition, total_page, extra_text, extra)
    sections(id, book_id, title, start_page, end_page, level)     -- one row per chapter
    pages(id, book_id, page_no, text)                              -- one row per page

Inside this project the rows of ``sections`` are called *chapters*. A chapter covers the pages
``start_page..end_page`` of its book. Page numbers in the store are corpus-wide; readers see
1-based page numbers inside the book (``local = page_no - first_page_no_of_book + 1``).

Chapter ids can exceed 2**53, so every id leaves this module as a string.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any

MAX_ID = 2**63 - 1
NULL_TEXT = {"null", "none", "n/a", "nan"}


def clean(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return None if not v or v.lower() in NULL_TEXT else v
    return v


def split_path(title: str | None) -> list[str]:
    """'通縣志要 / 卷之一疆域 / 沿革 / 沿革' -> ['通縣志要', '卷之一疆域', '沿革'] (repeats collapsed)."""
    out: list[str] = []
    for part in (title or "").split(" / "):
        part = part.strip()
        if part and (not out or out[-1] != part):
            out.append(part)
    return out


class Store:
    def __init__(self, path: str):
        self.path = path
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        self._local = threading.local()

    def _con(self) -> sqlite3.Connection:
        """One read-only connection per thread; reopened when the file is replaced (e.g. after a resync)."""
        ino = os.stat(self.path).st_ino
        con = getattr(self._local, "con", None)
        if con is None or self._local.ino != ino:
            if con is not None:
                con.close()
            con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            self._local.con, self._local.ino = con, ino
        return con

    # -- books -------------------------------------------------------------------------------

    def _book(self, con, book_id: str) -> dict[str, Any] | None:
        r = con.execute("SELECT * FROM books WHERE book_id=?", (book_id,)).fetchone()
        if r is None:
            return None
        extra = json.loads(r["extra"] or "{}")
        region = [x for x in (clean(extra.get("level1")), clean(extra.get("level2"))) if x]
        book = {"id": r["book_id"], "title": clean(r["title"]) or r["book_id"], "author": clean(r["author"]),
                "period": clean(r["period"]), "year": r["year"] or None,
                "edition": clean(r["edition"]) or clean(extra.get("edition")),
                "region": region, "pages": r["total_page"] or None}
        return {k: v for k, v in book.items() if v not in (None, [])}

    @staticmethod
    def _first_page(con, book_id: str) -> int | None:
        return con.execute("SELECT MIN(page_no) FROM pages WHERE book_id=?", (book_id,)).fetchone()[0]

    @staticmethod
    def _bounds(con, book_id: str) -> tuple[int | None, int | None]:
        return tuple(con.execute("SELECT MIN(page_no), MAX(page_no) FROM pages WHERE book_id=?", (book_id,)).fetchone())

    # -- chapters ----------------------------------------------------------------------------

    @staticmethod
    def _brief(r, bounds: tuple[int | None, int | None]) -> dict[str, Any]:
        path = split_path(r["title"])
        d = {"id": str(r["id"]), "title": path[-1] if path else "", "depth": max(len(path) - 1, 0)}
        base, top = bounds
        if base is not None and r["start_page"] is not None and base <= r["start_page"] <= top:
            d["page"] = r["start_page"] - base + 1
        return d

    def chapter(self, cid: int) -> dict[str, Any] | None:
        con = self._con()
        r = con.execute("SELECT id, book_id, title, start_page, end_page, level FROM sections WHERE id=?",
                        (cid,)).fetchone()
        if r is None:
            return None
        bid, s, e = r["book_id"], r["start_page"], r["end_page"]
        bounds = self._bounds(con, bid)
        base = bounds[0]
        n = 0
        if s is not None and e is not None and e >= s:
            n = con.execute("SELECT COUNT(*) FROM pages WHERE book_id=? AND page_no BETWEEN ? AND ?",
                            (bid, s, e)).fetchone()[0]
        prev = nxt = None
        if s is not None:
            p = con.execute("SELECT id, title, start_page FROM sections WHERE book_id=? AND "
                            "(start_page<? OR (start_page=? AND id<?)) ORDER BY start_page DESC, id DESC LIMIT 1",
                            (bid, s, s, cid)).fetchone()
            q = con.execute("SELECT id, title, start_page FROM sections WHERE book_id=? AND "
                            "(start_page>? OR (start_page=? AND id>?)) ORDER BY start_page, id LIMIT 1",
                            (bid, s, s, cid)).fetchone()
            prev = self._brief(p, bounds) if p else None
            nxt = self._brief(q, bounds) if q else None
        path = split_path(r["title"])
        out: dict[str, Any] = {
            "id": str(r["id"]), "title": path[-1] if path else "", "path": path,
            "book": self._book(con, bid) or {"id": bid, "title": bid},
            "pages": {"count": n}, "prev": prev, "next": nxt}
        if n:  # page numbers only when the range really has pages of this book
            first, last = con.execute("SELECT MIN(page_no), MAX(page_no) FROM pages WHERE book_id=? AND "
                                      "page_no BETWEEN ? AND ?", (bid, s, e)).fetchone()
            out["pages"].update({"first": first - base + 1, "last": last - base + 1})
        return out

    def chapter_pages(self, cid: int, offset: int, limit: int) -> list[dict[str, Any]] | None:
        con = self._con()
        r = con.execute("SELECT book_id, start_page, end_page FROM sections WHERE id=?", (cid,)).fetchone()
        if r is None:
            return None
        bid, s, e = r["book_id"], r["start_page"], r["end_page"]
        if s is None or e is None or e < s:
            return []
        base = self._first_page(con, bid)
        rows = con.execute("SELECT page_no, text FROM pages WHERE book_id=? AND page_no BETWEEN ? AND ? "
                           "ORDER BY page_no LIMIT ? OFFSET ?", (bid, s, e, limit, offset)).fetchall()
        return [{"page": x["page_no"] - base + 1, "text": x["text"]} for x in rows]

    def book_chapters(self, book_id: str) -> dict[str, Any] | None:
        con = self._con()
        book = self._book(con, book_id)
        if book is None:
            return None
        bounds = self._bounds(con, book_id)
        rows = con.execute("SELECT id, title, start_page FROM sections WHERE book_id=? "
                           "ORDER BY start_page IS NULL, start_page, id", (book_id,)).fetchall()
        return {"book": book, "chapters": [self._brief(x, bounds) for x in rows]}
