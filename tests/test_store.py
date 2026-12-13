from conftest import BIG

from gazetteer_reader.store import Store, split_path


def test_split_path_collapses_repeats():
    assert split_path("A / 卷一 / 學而 / 學而") == ["A", "卷一", "學而"]
    assert split_path(None) == []


def test_chapter(store_path):
    ch = Store(store_path).chapter(11)
    assert ch["id"] == "11" and ch["title"] == "學而" and ch["path"] == ["示例縣志", "卷一", "學而"]
    assert ch["pages"] == {"count": 2, "first": 2, "last": 3}         # book-local page numbers
    assert ch["book"] == {"id": "0002", "title": "示例縣志", "period": "民國", "region": ["北京市"], "pages": 4}
    assert ch["prev"]["id"] == "10" and ch["next"]["id"] == str(BIG)   # big id kept exact, as a string
    assert ch["next"]["page"] == 4


def test_bad_and_outside_ranges_have_no_pages(store_path):
    s = Store(store_path)
    assert s.chapter(13)["pages"]["count"] == 0 and s.chapter_pages(13, 0, 20) == []
    assert s.chapter(14)["pages"]["count"] == 0 and s.chapter_pages(14, 0, 20) == []
    assert s.chapter(999) is None and s.chapter_pages(999, 0, 20) is None


def test_pages_paginate(store_path):
    s = Store(store_path)
    assert [p["page"] for p in s.chapter_pages(11, 0, 1)] == [2]
    assert [p["page"] for p in s.chapter_pages(11, 1, 5)] == [3]


def test_book_chapters(store_path):
    toc = Store(store_path).book_chapters("0002")
    assert [c["id"] for c in toc["chapters"]][:3] == ["10", "11", str(BIG)]
    assert toc["chapters"][1] == {"id": "11", "title": "學而", "depth": 2, "page": 2}
    assert Store(store_path).book_chapters("nope") is None



def test_no_page_numbers_outside_the_book(store_path):
    s = Store(store_path)
    assert s.chapter(14)["pages"] == {"count": 0}
    toc = {c["id"]: c for c in s.book_chapters("0002")["chapters"]}
    assert "page" not in toc["14"] and toc["13"].get("page") is None
