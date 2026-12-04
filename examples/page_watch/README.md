# Page watch example

This page has a product price selected by `#price`. Serve it locally and create a watch with:

```sh
python3 -m http.server 8000 --directory examples/page_watch
browser-pilot watch add notebook-price http://localhost:8000/ --selector '#price' --headed
```

The first command prints the accepted price. Later checks compare the same visible text and write a self-contained HTML report:

```sh
browser-pilot watch check notebook-price
browser-pilot watch accept notebook-price
```

The smoke script serves this page over HTTP, changes the served price between checks, and verifies change detection, acceptance, and a missing selector:

```sh
python3 scripts/smoke-page-watch.py
```
