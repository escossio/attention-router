"""Offline tests for publication boundaries and existing-site preservation."""
from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from build_knowledge import (ANCHORS, BASE, BASE_FILES, LANGS, MANIFEST, ROOT,
                             build, digest, source_path)


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def select(self, tag, **attrs):
        return [a for t, a in self.tags if t == tag and all(a.get(k) == v for k, v in attrs.items())]


def tree(path):
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}


class KnowledgePublication(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.root = self.work / "repo"
        # CI uses the real, checked-out site and assets. The local extracted
        # snapshot may use explicit binary fixtures; the same copy assertions apply.
        for rel in [*BASE_FILES, MANIFEST, *(source_path(lang_code) for lang_code in LANGS)]:
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, dest)
        self.manifest = self.root / MANIFEST
        self.manifest.write_text(json.dumps({"schema": 1, "status": "review", "approved_sha256": {}}))
        self.out = self.work / "site"
        self.wiki = self.work / "wiki"

    def approve(self):
        self.manifest.write_text(json.dumps({"schema": 1, "status": "approved", "approved_sha256": {lang_code: digest((self.root / source_path(lang_code)).read_bytes()) for lang_code in LANGS}}))

    def pages(self):
        for lang_code, c in LANGS.items():
            p = self.out / c["route"] / "index.html"
            yield lang_code, c, p, Page(p)

    def test_review_build_is_byte_identical_to_existing_site(self):
        self.assertEqual(build(self.root, self.out), "baseline-only")
        self.assertEqual(tree(self.out), {d: (self.root / s).read_bytes() for s, d in BASE_FILES.items()})
        self.assertFalse(self.wiki.exists())

    def test_preview_keeps_existing_sections_and_assets(self):
        original = Page(self.root / "docs/site/index.html")
        self.assertEqual(build(self.root, self.out, preview=True), "review-preview")
        now = Page(self.out / "index.html")
        self.assertTrue(set(x["id"] for x in original.select("section") if "id" in x).issubset({x["id"] for x in now.select("section") if "id" in x}))
        self.assertEqual(original.select("video"), now.select("video"))
        self.assertEqual(original.select("source"), now.select("source"))
        for s, d in BASE_FILES.items():
            if d != "index.html":
                self.assertEqual((self.out / d).read_bytes(), (self.root / s).read_bytes())
        self.assertTrue(now.select("meta", name="robots", content="noindex, nofollow"))

    def test_preview_is_not_indexable_and_no_sitemap(self):
        build(self.root, self.out, preview=True)
        self.assertFalse((self.out / "sitemap.xml").exists())
        for lang_code, c, p, s in self.pages():
            self.assertEqual(s.select("html")[0]["lang"], lang_code)
            self.assertEqual(len(s.select("h1")), 1)
            self.assertEqual([a.get("id") for a in s.select("h2")], list(ANCHORS))
            self.assertFalse(s.select("script"))
            self.assertTrue(s.select("meta", name="robots", content="noindex, nofollow"))
            self.assertTrue(s.select("aside"))
            self.assertEqual(s.select("link", rel="canonical")[0]["href"], BASE + c["route"])
            self.assertEqual({a["hreflang"]: a["href"] for a in s.select("link", rel="alternate")}, {k: BASE + v["route"] for k, v in LANGS.items()})

    def test_internal_navigation_and_css(self):
        build(self.root, self.out, preview=True)
        for p in [self.out / "index.html", *(p for _, _, p, _ in self.pages())]:
            page = Page(p)
            for t, a in page.tags:
                if t not in {"a", "link", "video", "source"}:
                    continue
                for attr in ("href", "src", "poster"):
                    if attr not in a:
                        continue
                    url = urlsplit(a[attr])
                    if url.scheme or url.netloc or not url.path:
                        continue
                    dest = (p.parent / url.path).resolve()
                    self.assertTrue(dest.is_relative_to(self.out))
                    self.assertTrue(dest.is_file() or (dest / "index.html").is_file(), f"{p}: {a[attr]}")

    def test_approved_release_only_contains_expected_files(self):
        self.approve()
        self.assertEqual(build(self.root, self.out), "approved-release")
        expected = set(BASE_FILES.values()) | {v["route"] + "index.html" for v in LANGS.values()} | {"sitemap.xml"}
        self.assertEqual(set(tree(self.out)), expected)
        for _, _, p, s in self.pages():
            self.assertFalse(s.select("meta", name="robots"))
            self.assertFalse(s.select("aside"))
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        self.assertEqual({e.text for e in ET.parse(self.out / "sitemap.xml").findall(".//s:loc", ns)}, {BASE, *(BASE + v["route"] for v in LANGS.values())})
        self.assertFalse(self.wiki.exists())

    def test_changed_source_invalidates_approval(self):
        self.approve()
        p = self.root / source_path("en")
        p.write_bytes(p.read_bytes() + b"\nUnreviewed edit.\n")
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_unrecognized_publication_state_fails_closed(self):
        self.manifest.write_text('{"schema":1,"status":"live","approved_sha256":{}}')
        with self.assertRaisesRegex(ValueError, "Unknown publication state"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_wiki_projection_uses_exact_same_editorial_bytes(self):
        build(self.root, self.out, preview=True, wiki_output=self.wiki)
        for lang_code, name in (("en", "Infrastructure-Network-architecture.md"), ("pt-BR", "Infraestrutura-Redes-e-comunicação.md")):
            source = (self.root / source_path(lang_code)).read_bytes()
            self.assertTrue((self.wiki / name).read_bytes().endswith(source))
            page = Page(self.out / LANGS[lang_code]["route"] / "index.html")
            self.assertEqual(page.select("meta", name="editorial-source-sha256")[0]["content"], digest(source))
        self.assertFalse((self.out / "wiki").exists())

    def test_wiki_cannot_enter_deployment_tree(self):
        with self.assertRaises(ValueError):
            build(self.root, self.out, preview=True, wiki_output=self.out / "wiki")
        with self.assertRaises(ValueError):
            build(self.root, self.out, wiki_output=self.wiki)
        self.assertFalse(self.out.exists())

    def test_potential_private_details_and_unapproved_links_block_build(self):
        p = self.root / source_path("en")
        original = p.read_bytes()
        for extra in (b"\nPrivate address 192.168.0.5.\n", b"\n[unexpected](https://example.invalid/path)\n"):
            p.write_bytes(original + extra)
            with self.assertRaises(ValueError):
                build(self.root, self.out, preview=True)
            self.assertFalse(self.out.exists())

    def test_unknown_files_never_enter_site(self):
        self.approve()
        (self.root / "docs/site/draft-secret.txt").write_text("fixture must not publish")
        (self.root / "docs/public/knowledge/network/notes.md").write_text("fixture must not publish")
        build(self.root, self.out)
        self.assertFalse(any("draft-secret" in n or "notes.md" in n for n in tree(self.out)))
        self.assertFalse(any(n.endswith(".md") or n.endswith(".py") for n in tree(self.out)))

    def test_deterministic_generation_and_no_overwrite(self):
        self.approve()
        build(self.root, self.out)
        second = self.work / "second"
        build(self.root, second)
        self.assertEqual(tree(self.out), tree(second))
        with self.assertRaisesRegex(ValueError, "empty"):
            build(self.root, self.out)
        self.assertEqual(tree(self.out), tree(second))


if __name__ == "__main__":
    unittest.main(verbosity=2)
