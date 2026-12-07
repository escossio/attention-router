"""Build the existing Pages site, with a strictly allowlisted knowledge section.

Review builds do not enter the deploy artifact. An explicit approved manifest
with both editorial source digests is required for indexable Pages publication.
No Wiki checkout, remote access, or write operation is performed by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import mistune

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://escossio.github.io/attention-router/"
REPO = "https://github.com/escossio/attention-router"
KNOWLEDGE = Path("docs/public/knowledge")
MANIFEST = KNOWLEDGE / "publication.json"
LANGS = {
    "en": {
        "route": "network/", "other": "../pt-br/network/", "home": "../", "css": "../style.css",
        "title": "Infrastructure and network architecture | Attention Router",
        "description": "Attention Router network architecture, VLAN and container placement, packet capture, and engineering evidence.",
        "notice": "Review preview. Not an approved publication or production certification.",
        "other_label": "Português", "home_label": "Project home", "source_label": "Editorial source", "nav_label": "Language and sources",
    },
    "pt-BR": {
        "route": "pt-br/network/", "other": "../../network/", "home": "../../", "css": "../../style.css",
        "title": "Infraestrutura e arquitetura de rede | Attention Router",
        "description": "Arquitetura de rede do Attention Router, VLANs, posicionamento de containers, captura de pacotes e evidências de engenharia.",
        "notice": "Prévia para revisão. Não é publicação aprovada nem certificação de produção.",
        "other_label": "English", "home_label": "Página inicial", "source_label": "Fonte editorial", "nav_label": "Idioma e fontes",
    },
}
ANCHORS = ("reference-architecture", "network-placement", "network-and-authority", "lower-layer-evidence", "loss-and-performance", "open-gates", "sources")
BASE_FILES = {
    "docs/site/index.html": "index.html",
    "docs/site/style.css": "style.css",
    "docs/assets/social-preview.png": "assets/social-preview.png",
    "docs/assets/demo/attention-router-demo.mp4": "assets/demo/attention-router-demo.mp4",
    "docs/assets/demo/attention-router-demo-poster.png": "assets/demo/attention-router-demo-poster.png",
}
ALLOWED_HOSTS = {"github.com", "escossio.github.io"}
PRIVATE_PATTERNS = re.compile(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+\b|/root/|/srv/|BEGIN [A-Z ]*PRIVATE KEY|sk-proj-|gh[pousr]_[A-Za-z0-9]{20,}")
PAGE_CSS = """.knowledge{width:min(900px,calc(100% - 40px));margin:auto;padding:2rem 0 4rem;font-size:1.1rem;line-height:1.65}.knowledge h1{font-size:clamp(2.1rem,5vw,3.5rem);line-height:1.15;letter-spacing:-.03em}.knowledge h2{font-size:1.5rem;line-height:1.3;border-top:1px solid var(--line);padding-top:1.4rem;margin-top:2.2rem;scroll-margin-top:1rem}.knowledge p{max-width:78ch}.knowledge a,.knowledge-nav a{text-decoration:underline;text-underline-offset:3px;overflow-wrap:anywhere}.knowledge-nav{display:flex;flex-wrap:wrap;gap:1rem;padding:1.25rem 0;border-bottom:1px solid var(--line)}.review-notice{padding:.7rem 1rem;border-left:3px solid #f0c77a;color:#f5da9e;background:var(--panel)}a:focus-visible{outline:3px solid #f0c77a;outline-offset:3px}.knowledge-footer{overflow-wrap:anywhere}.knowledge-footer code{font-size:.8rem}"""


def source_path(lang: str) -> Path:
    return KNOWLEDGE / "network" / f"{lang}.md"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ArticleRenderer(mistune.HTMLRenderer):
    def __init__(self):
        super().__init__(escape=True)
        self.section = 0

    def heading(self, text: str, level: int, **attrs) -> str:
        if level == 2:
            if self.section >= len(ANCHORS):
                raise ValueError("Unexpected heading in approved article layout")
            attrs["id"] = ANCHORS[self.section]
            self.section += 1
        return super().heading(text, level, **attrs)


class SourceAudit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h1 = 0
        self.h2 = 0
        self.links = 0
        self.visible = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in {"script", "iframe", "object", "embed", "img", "form", "style", "video", "audio"}:
            raise ValueError(f"Unapproved article tag: {tag}")
        if tag == "h1":
            self.h1 += 1
        elif tag == "h2":
            self.h2 += 1
        elif tag == "a":
            u = urlsplit(a.get("href", ""))
            if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.password or u.port is not None:
                raise ValueError("Article evidence links must use allowlisted HTTPS hosts")
            self.links += 1

    def handle_data(self, data):
        self.visible.append(data)


def article_html(source: bytes) -> str:
    text = source.decode("utf-8")
    renderer = ArticleRenderer()
    article = mistune.create_markdown(renderer=renderer)(text)
    audit = SourceAudit()
    audit.feed(article)
    if audit.h1 != 1 or audit.h2 != len(ANCHORS) or audit.links < 10:
        raise ValueError("Article structure or evidence references incomplete")
    if PRIVATE_PATTERNS.search(text) or PRIVATE_PATTERNS.search(" ".join(audit.visible)):
        raise ValueError("Potential private detail in article; manual review required")
    return article


def load_sources(root: Path):
    config = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if set(config) != {"schema", "status", "approved_sha256"} or config["schema"] != 1:
        raise ValueError("Invalid publication manifest")
    sources = {lang: (root / source_path(lang)).read_bytes() for lang in LANGS}
    hashes = {lang: digest(data) for lang, data in sources.items()}
    if config["status"] == "review":
        if config["approved_sha256"] != {}:
            raise ValueError("Review manifest must not carry approvals")
    elif config["status"] == "approved":
        if config["approved_sha256"] != hashes:
            raise ValueError("Editorial source changed after approval; review again")
    else:
        raise ValueError("Unknown publication state")
    rendered = {lang: article_html(source) for lang, source in sources.items()}
    return config["status"], sources, hashes, rendered


def ensure_empty_output(root: Path, output: Path) -> Path:
    output = output.resolve()
    if output == root or output in root.parents or any(output == root / p or (root / p) in output.parents for p in ("docs", ".git", ".github")):
        raise ValueError("Output must be isolated from versioned sources")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be empty; never overwrite a previous site")
    return output


def render_page(lang: str, article: str, sha: str, preview: bool) -> str:
    cfg = LANGS[lang]
    other_lang = "pt-BR" if lang == "en" else "en"
    alternates = "\n".join(f'<link rel="alternate" hreflang="{lang_code}" href="{BASE}{v["route"]}">' for lang_code, v in LANGS.items())
    robots = '<meta name="robots" content="noindex, nofollow">' if preview else ''
    notice = f'<aside class="review-notice">{html.escape(cfg["notice"])}</aside>' if preview else ''
    # The footer points to the editorial path; the article SHA identifies the exact bytes.
    # Evidence links inside the source include the pinned original reference revision.
    return f'''<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(cfg['title'])}</title><meta name="description" content="{html.escape(cfg['description'])}">
<link rel="canonical" href="{BASE}{cfg['route']}">
{alternates}
{robots}<meta name="editorial-source-sha256" content="{sha}"><link rel="stylesheet" href="{cfg['css']}"><style>{PAGE_CSS}</style></head>
<body><header class="wrap"><nav class="knowledge-nav" aria-label="{cfg['nav_label']}"><a href="{cfg['home']}">{cfg['home_label']}</a><a href="{cfg['other']}" hreflang="{other_lang}">{cfg['other_label']}</a><a href="{REPO}/wiki">Wiki</a></nav></header>
<main class="knowledge">{notice}{article}</main><footer class="wrap knowledge-footer"><a href="{REPO}/blob/main/{source_path(lang).as_posix()}">{cfg['source_label']}</a><span>SHA-256: <code>{sha}</code></span></footer></body></html>'''


def add_home_navigation(index: str, preview: bool) -> str:
    marker = "    <section class=\"section demo wrap\" id=\"demo\">"
    if index.count(marker) != 1:
        raise ValueError("Existing site changed; review navigation placement")
    section = f'''    <section class="section wrap" id="technical-knowledge"><p class="eyebrow">ENGINEERING KNOWLEDGE</p><h2>Explore the system from the infrastructure up.</h2><p class="copy">Network placement, physical reference architecture, trust boundaries and dated engineering evidence.</p><div class="actions"><a class="button primary" href="network/">Network architecture (EN)</a><a class="button" href="pt-br/network/" lang="pt-BR">Arquitetura de rede (PT-BR)</a><a class="button" href="{REPO}/wiki">Engineering Wiki</a></div></section>\n'''
    result = index.replace(marker, section + marker, 1)
    if preview:
        result = result.replace("</head>", '<meta name="robots" content="noindex, nofollow"></head>', 1)
    return result


def write_sitemap(output: Path):
    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", ns)
    tree = ET.Element(f"{{{ns}}}urlset")
    for route in ["", *(cfg["route"] for cfg in LANGS.values())]:
        ET.SubElement(ET.SubElement(tree, f"{{{ns}}}url"), f"{{{ns}}}loc").text = BASE + route
    ET.ElementTree(tree).write(output / "sitemap.xml", encoding="utf-8", xml_declaration=True)


def build(root: Path, output: Path, *, preview: bool = False, wiki_output: Path | None = None):
    root = root.resolve()
    output = ensure_empty_output(root, output)
    if wiki_output is not None:
        if not preview:
            raise ValueError("Wiki projection is review-only")
        wiki_output = ensure_empty_output(root, wiki_output)
        if wiki_output == output or wiki_output in output.parents or output in wiki_output.parents:
            raise ValueError("Wiki draft must be outside the Pages tree")
    status, sources, hashes, rendered = load_sources(root)
    # All inputs are validated before the first write. Unknown files are never copied.
    for src in BASE_FILES:
        if not (root / src).is_file():
            raise FileNotFoundError(src)
    for src, dst in BASE_FILES.items():
        dest = output / dst
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / src, dest)
    if not preview and status == "review":
        return "baseline-only"
    index = output / "index.html"
    index.write_text(add_home_navigation(index.read_text(encoding="utf-8"), preview), encoding="utf-8")
    for lang, cfg in LANGS.items():
        dest = output / cfg["route"] / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(render_page(lang, rendered[lang], hashes[lang], preview), encoding="utf-8")
    if not preview:
        write_sitemap(output)
    if wiki_output is not None:
        wiki_output.mkdir(parents=True, exist_ok=True)
        for lang, data in sources.items():
            notice = LANGS[lang]["notice"]
            page = "Infraestrutura-Redes-e-comunicação.md" if lang == "pt-BR" else "Infrastructure-Network-architecture.md"
            (wiki_output / page).write_bytes(f"> **{notice}**\n> SHA-256: `{hashes[lang]}`\n\n".encode() + data)
    return "review-preview" if preview else "approved-release"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--wiki-output", type=Path)
    args = parser.parse_args()
    print(build(ROOT, args.output, preview=args.preview, wiki_output=args.wiki_output))


if __name__ == "__main__":
    main()
