"""Website builder: Markdown subset, changelog parsing, release links and a full offline build."""
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_site", root / "tools/build_site.py")
site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site)

# ---- Markdown subset

html = site.markdown(
    "Intro with `code`, **bold**, *italic* and a [link](../protocol/examples).\n"
    "\n"
    "- One\n"
    "  continues here\n"
    "  - Nested *item*\n"
    "- Two\n"
    "\n"
    "1. First\n"
    "2. Second\n"
    "\n"
    "| Field | Meaning |\n"
    "| --- | --- |\n"
    "| `v` | version <2> |\n"
    "\n"
    "```json\n"
    "{\"a\": \"<b>\"}\n"
    "```\n"
    "\n"
    "<!-- site:skip -->\n"
    "Repo-only text\n"
    "<!-- /site:skip -->\n"
    "## A `talk` heading\n",
    links=site.PROTOCOL_LINKS,
)
assert "<code>code</code>" in html and "<strong>bold</strong>" in html and "<em>italic</em>" in html, html
assert '<a href="#example-packets">link</a>' in html, "repo links are rewritten for the site"
assert "<ul><li>One continues here<ul><li>Nested <em>item</em></li></ul></li><li>Two</li></ul>" in html, html
assert "<ol><li>First</li><li>Second</li></ol>" in html, html
assert "<th>Field</th>" in html and "<td>version &lt;2&gt;</td>" in html, "tables render and escape"
assert '<pre data-lang="json"><code>{&quot;a&quot;: &quot;&lt;b&gt;&quot;}</code></pre>' in html, html
assert "Repo-only" not in html, "site:skip sections are left out"
assert '<h2 id="a-talk-heading">A <code>talk</code> heading</h2>' in html, html
assert "<script>" not in site.markdown("<script>alert(1)</script>"), "raw HTML is escaped"

# ---- Changelog

sections = site.changelog_sections((root / "CHANGELOG.md").read_text(encoding="utf-8"))
assert len(sections) >= 2, sections
assert re.match(r"^\d+\.\d+\.\d+$", sections[0]["version"]) and re.match(r"^\d{4}-\d{2}-\d{2}$", sections[0]["date"]), sections[0]
assert all("\n## " not in s["body"] for s in sections), "each section stops at the next heading"
assert site.nice_date("2026-10-12T16:10:28Z") == "12 October 2026"

# ---- Releases

release = {
    "tag_name": "v9.8.7",
    "published_at": "2026-10-12T16:10:28Z",
    "html_url": "https://github.com/JaseMK/AC-GridTalk/releases/tag/v9.8.7",
    "assets": [
        {"name": "GridTalk-9.8.7.zip", "size": 70000, "browser_download_url": "https://example.test/GridTalk-9.8.7.zip"},
        {"name": "AssettoCorsaNotifier-9.8.7.ts3_plugin", "size": 90000, "browser_download_url": "https://example.test/ts3"},
        {"name": "GridTalk-TS6-Relay-9.8.7.exe", "size": 250000, "browser_download_url": "https://example.test/relay"},
        {"name": "notes.txt", "size": 1, "browser_download_url": "https://example.test/other"},
    ],
}
info = site.release_info(release)
assert info["version"] == "9.8.7" and info["date"] == "12 October 2026", info
assert set(info["downloads"]) == {"app", "ts3", "relay"}, info["downloads"]
assert site.size_label(250000) == "244 KB" and site.size_label(3 * 1024 * 1024) == "3.0 MB"
fallback = site.release_info(None)
assert fallback["version"] is None and fallback["url"] == site.RELEASES_URL

# ---- Templates

rendered = site.render("{{> part }}<!-- if-image a.png -->A<!-- end-if --><!-- if-image b.png -->B<!-- end-if -->{{ x }}",
                       {"x": "X"}, {"part": "P"}, {"a.png"})
assert rendered == "PAX", rendered
try:
    site.render("{{ missing }}", {}, {}, set())
    raise AssertionError("unknown placeholders must fail the build")
except KeyError:
    pass

# ---- External links

page = site.open_external_links_in_new_tab(
    '<a href="https://github.com/x">GitHub</a><a href="changelog.html">Local</a>'
    '<a class="btn download" href="https://github.com/x/file.zip">File</a><a href="https://y" target="_self">Kept</a>')
assert '<a href="https://github.com/x" target="_blank" rel="noopener">GitHub</a>' in page, page
assert '<a href="changelog.html">Local</a>' in page, "local links stay in the same tab"
assert '<a class="btn download" href="https://github.com/x/file.zip">File</a>' in page, "downloads don't open a tab"
assert '<a href="https://y" target="_self">Kept</a>' in page, "an explicit target is left alone"

# ---- A whole build, with a saved release instead of the network

with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "site"
    site.build(out, info)
    index = (out / "index.html").read_text(encoding="utf-8")
    developers = (out / "developers.html").read_text(encoding="utf-8")
    changelog = (out / "changelog.html").read_text(encoding="utf-8")
    for page in (index, developers, changelog):
        assert "{{" not in page and "}}" not in page, "every placeholder is filled"
        assert re.search(r'assets/site\.css\?v=[0-9a-f]{10}"', page), "stylesheet link is fingerprinted"
    for url in ("https://example.test/GridTalk-9.8.7.zip", "https://example.test/ts3", "https://example.test/relay"):
        assert url in index, url
    assert "Download 9.8.7" in index and "<strong>9.8.7</strong>, released 12 October 2026." in index
    assert 'aria-current="page"' in developers and developers.count('aria-current="page"') == 1
    assert 'href="protocol/gridtalk-v2.schema.json"' in developers and 'id="example-state"' in developers
    assert "check_schema.py" not in developers, "repo test commands stay off the site"
    assert all('id="v{}"'.format(s["version"]) in changelog for s in sections), "every release is listed"
    assert (out / "assets/overlay/green.png").is_file() and (out / "protocol/gridtalk-v2.schema.json").is_file()
    assert json.loads((out / "protocol/examples/state.json").read_text(encoding="utf-8"))["event"] == "state"
    assert not (out / "_partials").exists() and not (out / "images/README.md").exists(), "private files aren't published"
    assert (out / ".nojekyll").exists()
    assert '<a class="nav-link" href="https://github.com/JaseMK/AC-GridTalk" target="_blank" rel="noopener">' in index
    assert index.count('href="https://buymeacoffee.com/zxlOwvV5ZG" target="_blank" rel="noopener"') == 2, \
        "coffee link in the header and the footer"
    assert 'download" href="https://example.test/GridTalk-9.8.7.zip">' in index, "download buttons stay in the tab"
    assert 'class="nav-link active" href="developers.html" aria-current="page"' in developers

print("PASS: website Markdown, changelog, release links, templates and offline build")
sys.exit(0)
