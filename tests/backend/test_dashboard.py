"""Serving the handler pages' build from the app."""

import pytest
from fastapi.testclient import TestClient

from backend.main import make_app

PAGE = "<html>the pages</html>"


@pytest.fixture
def dist(tmp_path):
    """A built dashboard: an index, an asset and a file outside it."""
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "index.html").write_text(PAGE)
    (tmp_path / "dist" / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "dist" / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("not served")
    return tmp_path / "dist"


@pytest.fixture
def pages(dist):
    return TestClient(make_app(dist))


def test_serves_the_index_at_the_root(pages):
    response = pages.get("/")
    assert response.status_code == 200
    assert response.text == PAGE


def test_serves_assets_and_other_files(pages):
    assert pages.get("/assets/app.js").text == "console.log(1)"
    assert pages.get("/favicon.svg").text == "<svg/>"


def test_a_page_route_gets_the_index_so_deep_links_load(pages):
    assert pages.get("/claims/CLM-1001").text == PAGE


def test_never_serves_a_file_outside_the_build(pages):
    assert pages.get("/..%2fsecret.txt").text == PAGE
    assert pages.get("/%2e%2e/secret.txt").text == PAGE


@pytest.mark.parametrize("path", ["/api/nope", "/agent/nope", "/api"])
def test_unknown_app_paths_are_json_404s(pages, path):
    response = pages.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found."}


def test_the_apps_own_routes_still_answer(pages):
    assert pages.get("/api/health").json() == {"ok": True}


def test_without_a_build_nothing_is_mounted(tmp_path):
    response = TestClient(make_app(tmp_path / "missing")).get("/")
    assert response.status_code == 404
