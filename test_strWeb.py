"""Unit tests for strWeb (non-GUI components)"""
import json
import os
import tempfile
import pytest

# ── import targets ────────────────────────────────────────────────────────────
from strWeb import HTMLToSegments, Settings


# ── HTMLToSegments ────────────────────────────────────────────────────────────

def parse(html: str, base: str = "https://example.com/") -> list:
    p = HTMLToSegments()
    p.feed(html)
    return p.result(base)


def texts(segs):
    return "".join(t for t, _ in segs)


def links(segs):
    return [(t, u) for t, u in segs if isinstance(u, str)]


class TestHTMLToSegments:
    def test_plain_text(self):
        segs = parse("<p>Hello World</p>")
        assert "Hello World" in texts(segs)

    def test_link_extracted(self):
        segs = parse('<a href="https://example.com/page">Click me</a>')
        lnks = links(segs)
        assert len(lnks) == 1
        assert lnks[0][0] == "Click me"
        assert lnks[0][1] == "https://example.com/page"

    def test_relative_url_resolved(self):
        segs = parse('<a href="/about">About</a>', base="https://example.com/")
        lnks = links(segs)
        assert lnks[0][1] == "https://example.com/about"

    def test_script_content_skipped(self):
        segs = parse("<script>alert('xss')</script><p>Safe</p>")
        assert "alert" not in texts(segs)
        assert "Safe" in texts(segs)

    def test_style_content_skipped(self):
        segs = parse("<style>body { color: red }</style><p>Visible</p>")
        assert "color" not in texts(segs)
        assert "Visible" in texts(segs)

    def test_javascript_link_dropped(self):
        segs = parse('<a href="javascript:void(0)">JS link</a>')
        assert links(segs) == []

    def test_mailto_link_dropped(self):
        segs = parse('<a href="mailto:user@example.com">Mail</a>')
        assert links(segs) == []

    def test_br_produces_newline(self):
        segs = parse("line1<br>line2")
        t = texts(segs)
        assert "line1" in t
        assert "line2" in t
        assert "\n" in t

    def test_list_items(self):
        segs = parse("<ul><li>Item A</li><li>Item B</li></ul>")
        t = texts(segs)
        assert "Item A" in t
        assert "Item B" in t
        assert "\u2022" in t  # bullet

    def test_html_entities_decoded(self):
        segs = parse("<p>&amp; &lt; &gt;</p>")
        t = texts(segs)
        assert "&" in t
        assert "<" in t
        assert ">" in t

    def test_multiple_links(self):
        html = '<a href="/a">A</a> text <a href="/b">B</a>'
        segs = parse(html, base="https://example.com/")
        lnks = links(segs)
        assert len(lnks) == 2
        assert lnks[0][1] == "https://example.com/a"
        assert lnks[1][1] == "https://example.com/b"

    def test_empty_href_dropped(self):
        segs = parse('<a href="">Empty</a>')
        assert links(segs) == []


# ── Settings ──────────────────────────────────────────────────────────────────

class TestSettings:
    def test_defaults(self, tmp_path, monkeypatch):
        path = str(tmp_path / "settings.json")
        monkeypatch.setattr("strWeb.SETTINGS_PATH", path)
        s = Settings()
        assert s.font_size == 10
        assert s.last_url == ""
        assert s.favorites == []

    def test_save_and_load(self, tmp_path, monkeypatch):
        path = str(tmp_path / "settings.json")
        monkeypatch.setattr("strWeb.SETTINGS_PATH", path)

        s = Settings()
        s.font_size = 14
        s.last_url = "https://example.com"
        s.favorites = [{"name": "Example", "url": "https://example.com"}]
        s.save()

        s2 = Settings()
        assert s2.font_size == 14
        assert s2.last_url == "https://example.com"
        assert len(s2.favorites) == 1
        assert s2.favorites[0]["name"] == "Example"

    def test_corrupt_file_ignored(self, tmp_path, monkeypatch):
        path = str(tmp_path / "settings.json")
        monkeypatch.setattr("strWeb.SETTINGS_PATH", path)
        with open(path, "w") as f:
            f.write("not json {{")
        s = Settings()  # should not raise
        assert s.font_size == 10

    def test_font_size_bounds(self, tmp_path, monkeypatch):
        path = str(tmp_path / "settings.json")
        monkeypatch.setattr("strWeb.SETTINGS_PATH", path)
        with open(path, "w") as f:
            json.dump({"font_size": "bad"}, f)
        # bad value → ValueError on int() → falls back to default
        s = Settings()
        assert s.font_size == 10
