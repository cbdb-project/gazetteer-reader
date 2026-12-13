import json
import sqlite3

import pytest

BIG = 509958574894616962          # > 2**53: must survive as a string


def make_store(path):
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE books(book_id TEXT PRIMARY KEY, title TEXT, author TEXT, period TEXT, year INTEGER, edition TEXT,
                       total_page INTEGER, extra_text TEXT, extra TEXT);
    CREATE TABLE sections(id INTEGER PRIMARY KEY, book_id TEXT NOT NULL, title TEXT, start_page INTEGER,
                          end_page INTEGER, level INTEGER);
    CREATE TABLE pages(id INTEGER PRIMARY KEY, book_id TEXT NOT NULL, page_no INTEGER NOT NULL, text TEXT NOT NULL);
    CREATE INDEX sections_book ON sections(book_id, start_page);
    CREATE INDEX pages_book ON pages(book_id, page_no);
    """)
    con.execute("INSERT INTO books VALUES('0002','示例縣志',NULL,'民國',NULL,NULL,4,'',?)",
                (json.dumps({"level1": "北京市", "level2": "NULL", "edition": None}),))
    con.execute("INSERT INTO books VALUES('0003','另一志','某人','清',1880,NULL,1,'',NULL)")
    # Book 0002 occupies corpus pages 1001..1004; book 0003 page 2001.
    pages = [("0002", 1001, "序 第一頁"), ("0002", 1002, "卷一  學而時習之【注 文】\n不亦說乎"),
             ("0002", 1003, "學 而 時習之"), ("0002", 1004, "卷二"), ("0003", 2001, "只有一頁")]
    con.executemany("INSERT INTO pages(book_id,page_no,text) VALUES(?,?,?)", pages)
    con.executemany("INSERT INTO sections VALUES(?,?,?,?,?,?)", [
        (10, "0002", "示例縣志 / 序", 1001, 1001, 1),
        (11, "0002", "示例縣志 / 卷一 / 學而 / 學而", 1002, 1003, 1),
        (BIG, "0002", "示例縣志 / 卷二", 1004, 1004, 1),
        (13, "0002", "示例縣志 / 壞範圍", 1005, 1004, 1),        # end < start
        (14, "0002", "示例縣志 / 書外", 5000, 5001, 1),          # outside the book
        (20, "0003", "另一志 / 全", 2001, 2001, 1),
    ])
    con.commit()
    con.close()


@pytest.fixture
def store_path(tmp_path):
    p = tmp_path / "store.sqlite"
    make_store(p)
    return str(p)
