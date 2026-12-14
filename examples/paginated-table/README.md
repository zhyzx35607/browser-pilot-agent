# Paginated order table

This static local example has three pages and seven order rows total. Each page
uses the same `#orders` table; the next-page link is `#next-page` on pages 1 and
2. The last page has a disabled next-page indicator.

Serve the files from this directory, then open the first page:

```sh
python3 -m http.server 8765 --bind 127.0.0.1
```

Open `http://127.0.0.1:8765/page-1.html`. Pagination uses ordinary links between
local HTML files only. The example has no scripts, forms, remote requests, or
business actions.
