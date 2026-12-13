# Gazetteer Reader

**English** · [繁體中文](#繁體中文)

A small, modern web reader for **chapters of digitised gazetteers**. Open `/?chapter=<id>` and the
reader shows that chapter's page text, with the book's table of contents, previous/next chapter,
horizontal or vertical layout, adjustable type size, find-in-chapter and one-click citation.

* **No dependencies.** Python standard library on the server, plain HTML/CSS/JavaScript in the browser
  (no frameworks, no CDN, strict Content-Security-Policy).
* **Reads a SQLite store, read-only.** The store is the page-text store produced by
  [fulltext-search-api](https://github.com/cbdb-project/fulltext-search-api) (`fulltext-search import`).
  The reader never writes to it and never talks to any other database.
* **Access control built in.** HTTP Basic sign-in for everything except `/healthz`; the user name and
  password come only from the environment (or a local `.env`, which is git-ignored). Repeated failed
  sign-ins lock a client out for ten minutes, and each client is rate-limited.

## Reading

| | |
|---|---|
| `/?chapter=173` | open a chapter |
| ← / → | previous / next chapter (reversed in vertical layout, which reads right to left) |
| `/` | find in chapter; matches ignore the layout spaces of the source text |
| 橫 / 直 | horizontal / vertical layout |
| A− / A＋ | type size |
| 緊排 | hide layout spaces (the source uses spaces for gaps and line layout) |
| 複製引用 | copy a citation: book, period, chapter path, pages, link |

Page numbers are 1-based inside each book. Text in 【】 (interlinear notes in the source) is shown smaller.
Chapters whose page range lies outside their book say so instead of showing an empty page.

## Run locally

```bash
cp .env.example .env        # set READER_STORE, READER_USER, READER_PASSWORD
pip install -e ".[dev]"
gazetteer-reader            # http://127.0.0.1:8765/?chapter=173
pytest
```

`READER_AUTH=off` turns access control off for local development; the server refuses to start without
credentials otherwise.

## JSON endpoints

Used by the page; same access control.

| Endpoint | Returns |
|---|---|
| `GET /api/chapters/{id}` | `id`, `title`, `path`, `book` (`title`, `period`, `region`, `author`, `edition`, `pages`), `pages` (`count`, `first`, `last`), `prev`, `next` |
| `GET /api/chapters/{id}/pages?offset=0&limit=20` | `pages`: `[{page, text}]`, at most 50 per request |
| `GET /api/books/{id}/chapters` | `book`, `chapters`: `[{id, title, depth, page}]` |
| `GET /healthz` | liveness (no sign-in) |

Chapter ids can exceed 2^53, so ids are strings in every response.

## Deploy

Run it as its own user with read access to the store, behind your firewall or a TLS proxy, with
`deploy/gazetteer-reader.service` as a starting point. Without TLS the Basic credentials cross the network
in clear text: treat them as a gate against casual access, not as protection against eavesdropping.

License: MIT.

---

## 繁體中文

一個小巧、現代的**數位化方志章節閱讀器**。打開 `/?chapter=<編號>`，即可閱讀該章節的逐頁正文，並提供全書目錄、
上一章／下一章、橫排或直排、字號調整、章內查找與一鍵複製引用。

* **零依賴**：伺服器只用 Python 標準函式庫，瀏覽器端是純 HTML/CSS/JavaScript（無框架、無 CDN、嚴格的 CSP）。
* **唯讀讀取 SQLite store**：store 由 [fulltext-search-api](https://github.com/cbdb-project/fulltext-search-api)
  的 `fulltext-search import` 產生。閱讀器從不寫入，也不連接其他資料庫。
* **內建存取控制**：除 `/healthz` 外全部需要 HTTP Basic 登入；帳號與密碼只從環境變數（或本機、已被 git 忽略的 `.env`）讀取。
  連續登入失敗會鎖定該來源十分鐘，並對每個來源限流。

### 閱讀

* `/?chapter=173` 打開章節；← / → 上一章／下一章（直排由右至左，方向相反）；`/` 章內查找（忽略原文的版面空白）。
* 橫／直切換排版；A−／A＋ 調整字號；「緊排」隱去原文用來表示空缺與版面的空白；「複製引用」複製書名、時代、章節路徑、頁碼與連結。
* 頁碼為書內頁碼（從 1 起）。原文【】內的雙行小注以較小字顯示。頁碼範圍不在本書內的章節會明確提示，而不是顯示空白。

### 本機執行與部署

見上方英文說明。沒有 TLS 時，Basic 帳密在網路上近乎明文傳輸，只能防止隨意存取，不能防竊聽。

授權：MIT。
