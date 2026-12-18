"""Build the GridTalk website from site/ into build/site (standard library only).

The pages in site/ are templates. This fills them with:
- download links for the latest *published* GitHub release (drafts are skipped,
  so the site only moves to a new version once you publish it),
- CHANGELOG.md, for the "what's new" section and the changelog page,
- docs/SENDER_PROTOCOL.md, the JSON Schema and example packets, for the
  developer page,
- the overlay's own textures, for the live replica on the home page.

Usage:
    python tools/build_site.py                 # asks GitHub for the latest release
    python tools/build_site.py --offline       # no network; download buttons open the releases page
    python tools/build_site.py --release-json release.json   # use a saved API response

GitHub Actions sets GITHUB_TOKEN, which is sent with the API request if present.
"""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "JaseMK/AC-GridTalk"
REPO_URL = "https://github.com/" + REPO
RELEASES_URL = REPO_URL + "/releases/latest"

# Release files, by what they are.
DOWNLOADS = {
    "app": re.compile(r"^GridTalk-[\d.]+\.zip$"),
    "ts3": re.compile(r"^AssettoCorsaNotifier-[\d.]+\.ts3_plugin$"),
    "relay": re.compile(r"^GridTalk-TS6-Relay-[\d.]+\.exe$"),
}

# Links in the protocol doc point into the repo; on the site they point at the published copies.
PROTOCOL_LINKS = {
    "../protocol/gridtalk-v2.schema.json": "protocol/gridtalk-v2.schema.json",
    "../protocol/examples": "#example-packets",
}


# ---------------------------------------------------------------- Markdown

def slug(text):
    """An id for a heading: lower case, words joined by hyphens."""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"[\s_-]+", "-", text).strip("-")


def inline(text, links=None):
    """Inline Markdown: `code`, [links](url), **bold** and *italic*. Everything else is escaped."""
    parts = re.split(r"(`[^`]+`)", text)
    out = []
    for part in parts:
        if len(part) > 1 and part.startswith("`") and part.endswith("`"):
            out.append("<code>" + html.escape(part[1:-1]) + "</code>")
            continue
        part = html.escape(part, quote=False)

        def link(match):
            target = html.unescape(match.group(2))
            target = (links or {}).get(target, target)
            return '<a href="{}">{}</a>'.format(html.escape(target), match.group(1))

        part = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, part)
        part = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", part)
        part = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", part)
        out.append(part)
    return "".join(out)


LIST_ITEM = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")


def markdown(source, links=None, heading_offset=0):
    """Convert the Markdown our docs use to HTML: headings, paragraphs, nested lists,
    pipe tables and fenced code. Text between <!-- site:skip --> and
    <!-- /site:skip --> is left out (it stays visible on GitHub)."""
    source = re.sub(r"<!-- site:skip -->.*?<!-- /site:skip -->\n?", "", source, flags=re.S)
    lines = source.split("\n")
    out = []
    i = 0
    paragraph = []

    def flush():
        if paragraph:
            out.append("<p>" + inline(" ".join(paragraph), links) + "</p>")
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush()
            language = stripped[3:].strip()
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            attr = ' data-lang="{}"'.format(html.escape(language)) if language else ""
            out.append("<pre{}><code>{}</code></pre>".format(attr, html.escape("\n".join(body))))
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush()
            level = min(6, len(heading.group(1)) + heading_offset)
            content = inline(heading.group(2), links)
            out.append('<h{0} id="{1}">{2}</h{0}>'.format(level, slug(content), content))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
            head = "".join("<th>" + inline(c, links) + "</th>" for c in cells[0])
            body = "".join(
                "<tr>" + "".join("<td>" + inline(c, links) + "</td>" for c in row) + "</tr>"
                for row in cells[2:]
            )
            out.append('<div class="table-responsive"><table class="table table-sm table-striped table-bordered align-top">'
                       '<thead class="table-light"><tr>{}</tr></thead><tbody>{}</tbody></table></div>'
                       .format(head, body))
            continue

        if LIST_ITEM.match(line):
            flush()
            items = []
            while i < len(lines) and lines[i].strip():
                match = LIST_ITEM.match(lines[i])
                if match:
                    items.append([len(match.group(1)), match.group(2)[0].isdigit(), match.group(3)])
                elif items:
                    items[-1][2] += " " + lines[i].strip()
                i += 1
            out.append(render_list(items, links))
            continue

        if not stripped:
            flush()
        elif not stripped.startswith("<!--"):
            paragraph.append(stripped)
        i += 1

    flush()
    return "\n".join(out)


def render_list(items, links):
    """Nested lists from (indent, ordered, text) items."""
    html_parts = []
    stack = []  # (indent, tag)
    for indent, ordered, text in items:
        tag = "ol" if ordered else "ul"
        while stack and indent < stack[-1][0]:
            html_parts.append("</li></{}>".format(stack.pop()[1]))
        if not stack or indent > stack[-1][0]:
            html_parts.append("<{}>".format(tag))
            stack.append((indent, tag))
        else:
            html_parts.append("</li>")
        html_parts.append("<li>" + inline(text, links))
    while stack:
        html_parts.append("</li></{}>".format(stack.pop()[1]))
    return "".join(html_parts)


# ---------------------------------------------------------------- Changelog

def changelog_sections(text):
    """CHANGELOG.md as a list of {version, date, body} in file order (newest first)."""
    sections = []
    for match in re.finditer(r"^## (\S+)(?:[ \t]+[—-][ \t]+([^\n]+))?\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S):
        sections.append({"version": match.group(1), "date": (match.group(2) or "").strip(),
                         "body": match.group(3).strip()})
    return sections


def nice_date(value):
    """'2026-10-12' or an ISO timestamp as '12 October 2026'."""
    try:
        parsed = datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        return value
    return "{} {}".format(parsed.day, parsed.strftime("%B %Y"))


# ---------------------------------------------------------------- Releases

def fetch_release(token):
    request = urllib.request.Request(
        "https://api.github.com/repos/{}/releases/latest".format(REPO),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "gridtalk-site-builder"},
    )
    if token:
        request.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def release_info(release):
    """What the pages need from a GitHub release, or fallbacks when there isn't one."""
    if release is None:
        return {"version": None, "date": None, "url": RELEASES_URL, "downloads": {}}
    downloads = {}
    for asset in release.get("assets", []):
        for key, pattern in DOWNLOADS.items():
            if pattern.match(asset["name"]):
                downloads[key] = {"url": asset["browser_download_url"], "name": asset["name"],
                                  "size": asset.get("size", 0)}
    return {
        "version": release["tag_name"].lstrip("v"),
        "date": nice_date(release.get("published_at") or ""),
        "url": release.get("html_url") or RELEASES_URL,
        "downloads": downloads,
    }


def size_label(size):
    if not size:
        return ""
    if size >= 1024 * 1024:
        return "{:.1f} MB".format(size / 1024 / 1024)
    return "{} KB".format(max(1, round(size / 1024)))


# ---------------------------------------------------------------- Pages

def render(template, values, includes, images):
    """Fill {{ name }} placeholders, {{> partial }} includes and image-dependent blocks."""
    template = re.sub(r"\{\{>\s*(\w+)\s*\}\}", lambda m: includes[m.group(1)], template)
    # <!-- if-image name.png --> ... <!-- end-if --> appears only when site/images/name.png exists.
    template = re.sub(
        r"<!-- if-image ([\w.-]+) -->(.*?)<!-- end-if -->",
        lambda m: m.group(2) if m.group(1) in images else "",
        template,
        flags=re.S,
    )

    def value(match):
        key = match.group(1)
        if key not in values:
            raise KeyError("No value for {{ " + key + " }}")
        return values[key]

    return re.sub(r"\{\{\s*(\w+)\s*\}\}", value, template)


def page_values(info, sections, protocol_doc, examples):
    version = info["version"]
    # The developer page has its own title, so drop the doc's; its sections become the contents list.
    protocol_html = markdown(re.sub(r"^# .*\n+", "", protocol_doc, count=1), links=PROTOCOL_LINKS)
    protocol_toc = "".join(
        '<a class="list-group-item list-group-item-action" href="#{}">{}</a>'.format(anchor, text)
        for anchor, text in re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', protocol_html)
    )
    latest = next((s for s in sections if s["version"] == version), sections[0] if sections else None)
    # Changes whenever the stylesheet or script does, so browsers never use a stale copy.
    fingerprint = hashlib.sha256()
    for asset in ("site.css", "site.js"):
        fingerprint.update((ROOT / "site" / "assets" / asset).read_bytes())
    values = {
        "asset_version": fingerprint.hexdigest()[:10],
        "repo_url": html.escape(REPO_URL),
        "releases_url": html.escape(info["url"]),
        "version": html.escape(version or "latest"),
        "released": html.escape(", released " + info["date"]) if info["date"] else "",
        "whats_new_version": html.escape(latest["version"] if latest else ""),
        "whats_new": markdown(latest["body"]) if latest else "",
        "changelog": "\n".join(
            '<section class="card section-card release mb-4" id="v{v}">'
            '<div class="card-header"><h2>{v} <span class="release-date">{d}</span></h2></div>'
            '<div class="card-body changes">{b}'
            '<p class="mb-0"><a href="{u}/releases/tag/v{v}">Release page</a></p></div></section>'.format(
                v=html.escape(s["version"]), d=html.escape(nice_date(s["date"])), b=markdown(s["body"]),
                u=html.escape(REPO_URL))
            for s in sections
        ),
        "protocol": protocol_html,
        "protocol_toc": protocol_toc,
        "examples": "\n".join(
            '<figure class="example" id="example-{slug}"><figcaption><code>{name}</code></figcaption>'
            '<pre data-lang="json"><code>{body}</code></pre></figure>'.format(
                slug=slug(Path(name).stem), name=html.escape(name), body=html.escape(body))
            for name, body in examples
        ),
    }
    for key in DOWNLOADS:
        download = info["downloads"].get(key)
        values[key + "_url"] = html.escape(download["url"] if download else info["url"])
        values[key + "_name"] = html.escape(download["name"] if download else "from the releases page")
        values[key + "_size"] = html.escape(size_label(download["size"]) if download else "")
    return values


def build(out, info):
    site = ROOT / "site"
    if out.exists():
        shutil.rmtree(out)
    # Copy everything except templates' private parts (_partials) and notes (*.md).
    shutil.copytree(site, out, ignore=shutil.ignore_patterns("_*", "*.md"))

    overlay = out / "assets" / "overlay"
    overlay.mkdir(parents=True, exist_ok=True)
    for texture in (ROOT / "ac_app" / "GridTalk" / "assets").glob("*.png"):
        shutil.copy2(texture, overlay / texture.name)

    protocol = out / "protocol"
    (protocol / "examples").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "protocol" / "gridtalk-v2.schema.json", protocol / "gridtalk-v2.schema.json")
    examples = []
    for example in sorted((ROOT / "protocol" / "examples").glob("*.json"), key=example_order):
        shutil.copy2(example, protocol / "examples" / example.name)
        examples.append((example.name, example.read_text(encoding="utf-8").strip()))
    (out / ".nojekyll").write_text("", encoding="utf-8")

    includes = {p.stem: p.read_text(encoding="utf-8") for p in (site / "_partials").glob("*.html")}
    images = {p.name for p in (site / "images").glob("*")} if (site / "images").is_dir() else set()
    values = page_values(
        info,
        changelog_sections((ROOT / "CHANGELOG.md").read_text(encoding="utf-8")),
        (ROOT / "docs" / "SENDER_PROTOCOL.md").read_text(encoding="utf-8"),
        examples,
    )
    pages = ("index", "developers", "changelog")
    for page in site.glob("*.html"):
        name = page.stem
        page_values_for = dict(values, **{"current_" + n: "" for n in pages}, **{"active_" + n: "" for n in pages})
        page_values_for["current_" + name] = ' aria-current="page"'
        page_values_for["active_" + name] = " active"
        rendered = render(page.read_text(encoding="utf-8"), page_values_for, includes, images)
        (out / page.name).write_text(open_external_links_in_new_tab(rendered), encoding="utf-8")


def open_external_links_in_new_tab(page):
    """Links to other sites open in a new tab. Download buttons don't: they only fetch a file."""
    def add_target(match):
        tag = match.group(0)
        if re.search(r'\btarget=', tag) or re.search(r'class="[^"]*\bdownload\b', tag):
            return tag
        return tag[:-1] + ' target="_blank" rel="noopener">'

    return re.sub(r'<a\b[^>]*\bhref="https?://[^"]*"[^>]*>', add_target, page)


def example_order(path):
    """Examples in the order a sender uses them."""
    order = ["reset", "state", "talk-start", "talk-stop", "disconnected", "bridge-status", "legacy-reset"]
    return (order.index(path.stem) if path.stem in order else len(order), path.stem)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "site")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--offline", action="store_true", help="don't ask GitHub; link to the releases page")
    source.add_argument("--release-json", type=Path, help="use a saved GitHub API release response")
    args = parser.parse_args()

    if args.release_json:
        release = json.loads(args.release_json.read_text(encoding="utf-8"))
    elif args.offline:
        release = None
    else:
        try:
            release = fetch_release(os.environ.get("GITHUB_TOKEN"))
        except Exception as error:  # noqa: BLE001 - any failure means no release data
            sys.exit("Couldn't get the latest release from GitHub ({}). Use --offline to build without it.".format(error))

    info = release_info(release)
    build(args.out.resolve(), info)
    print("Built the site in {} ({})".format(args.out, "version " + info["version"] if info["version"] else "no release"))


if __name__ == "__main__":
    main()
