"""Serving the handler pages' build from the app, so the pages and `/api` share an
origin and the session cookie and the Origin check hold."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

DIST = Path(__file__).resolve().parents[2] / "dashboard" / "dist"
INDEX = "index.html"
APP_PREFIXES = ("api", "agent")


def mount_dashboard(app: FastAPI, dist: Path = DIST) -> None:
    """Serve `dist` at `/` when it has been built: its assets, then any other file
    in it, then `index.html` for the pages' own routes. Paths under `/api` and
    `/agent` that no route took are 404s, never the pages. Mount last, so the
    app's own routes win."""
    root = dist.resolve()
    if not (root / INDEX).is_file():
        return
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        if path.split("/", maxsplit=1)[0] in APP_PREFIXES:
            raise HTTPException(404, "Not found.")
        file = (root / path).resolve()
        if file.is_file() and file.is_relative_to(root):
            return FileResponse(file)
        return FileResponse(root / INDEX)
