"""Offline tests for publication boundaries and existing-site preservation."""
from __future__ import annotations

from html.parser import HTMLParser
from itertools import combinations
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from build_knowledge import (ANCHORS, BASE, BASE_FILES, DOMAINS, LANGS, MANIFEST,
                             ROOT, build, digest, source_path)


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.cells = []
        self.cell_text = None
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in {"th", "td"}:
            self.cell_text = []

    def handle_data(self, data):
        if self.cell_text is not None:
            self.cell_text.append(data)

    def handle_endtag(self, tag):
        if tag in {"th", "td"} and self.cell_text is not None:
            self.cells.append((tag, "".join(self.cell_text).strip()))
            self.cell_text = None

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
        for rel in [*BASE_FILES, MANIFEST, *(source_path(lang, domain)
                    for domain, cfg in DOMAINS.items() for lang in cfg["langs"])]:
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, dest)
        self.manifest = self.root / MANIFEST
        self.write_config({"schema": 2, "domains": {
            domain: {"status": "review", "approved_sha256": {}} for domain in DOMAINS
        }})
        self.out = self.work / "site"
        self.wiki = self.work / "wiki"

    def read_config(self):
        return json.loads(self.manifest.read_text())

    def write_config(self, config):
        self.manifest.write_text(json.dumps(config))

    def approve(self, domain="network"):
        config = self.read_config()
        config["domains"][domain] = {
            "status": "approved",
            "approved_sha256": {
                lang: digest((self.root / source_path(lang, domain)).read_bytes())
                for lang in DOMAINS[domain]["langs"]
            },
        }
        self.write_config(config)

    def review(self, domain):
        config = self.read_config()
        config["domains"][domain] = {"status": "review", "approved_sha256": {}}
        self.write_config(config)

    def pages(self, domain="network"):
        for lang_code, c in DOMAINS[domain]["langs"].items():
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
        for p in [self.out / "index.html",
                  *(p for domain in DOMAINS for _, _, p, _ in self.pages(domain))]:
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

    def test_governance_decisions_render_as_semantic_tables_in_both_languages(self):
        self.approve("governance-authority")
        build(self.root, self.out)
        headers = {
            "en": ["Condition at this evaluator", "Result"],
            "pt-BR": ["Condição neste avaliador", "Resultado"],
        }
        expected_results = ["UNAVAILABLE", "DENY", "REQUIRES_APPROVAL", "ALLOW"]
        for lang, _, _, page in self.pages("governance-authority"):
            with self.subTest(lang=lang):
                self.assertEqual(len(page.select("table")), 1)
                self.assertEqual(len(page.select("thead")), 1)
                self.assertEqual(len(page.select("tbody")), 1)
                self.assertEqual(len(page.select("tr")), 5)
                self.assertEqual([text for tag, text in page.cells if tag == "th"], headers[lang])
                values = [text for tag, text in page.cells if tag == "td"]
                self.assertEqual(len(values), 8)
                self.assertTrue(all(values[::2]))
                self.assertEqual(values[1::2], expected_results)

    def test_changed_source_invalidates_approval(self):
        self.approve()
        p = self.root / source_path("en")
        p.write_bytes(p.read_bytes() + b"\nUnreviewed edit.\n")
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_unrecognized_publication_state_fails_closed(self):
        config = self.read_config()
        config["domains"]["network"]["status"] = "live"
        self.write_config(config)
        with self.assertRaisesRegex(ValueError, "Unknown publication state"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_wiki_projection_uses_exact_same_editorial_bytes(self):
        build(self.root, self.out, preview=True, wiki_output=self.wiki)
        for domain, cfg in DOMAINS.items():
            for lang_code, name in cfg["wiki"].items():
                source = (self.root / source_path(lang_code, domain)).read_bytes()
                self.assertTrue((self.wiki / name).read_bytes().endswith(source))
                page = Page(self.out / cfg["langs"][lang_code]["route"] / "index.html")
                self.assertEqual(page.select("meta", name="editorial-source-sha256")[0]["content"], digest(source))
        self.assertEqual(set(tree(self.wiki)), {
            name for cfg in DOMAINS.values() for name in cfg["wiki"].values()
        })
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


    def test_mixed_release_does_not_publish_review_domain(self):
        self.approve("network")
        build(self.root, self.out)
        baseline = tree(self.out)
        domain = "execution-environments"
        for cfg in DOMAINS[domain]["langs"].values():
            self.assertNotIn(cfg["route"] + "index.html", baseline)
            self.assertNotIn(cfg["route"].encode(), baseline["index.html"])
            self.assertNotIn((BASE + cfg["route"]).encode(), baseline["sitemap.xml"])
        # An unapproved edit must not leak into an otherwise unchanged release.
        draft = self.root / source_path("en", domain)
        draft.write_bytes(draft.read_bytes() + b"\nReview-only text.\n")
        second = self.work / "second"
        build(self.root, second)
        self.assertEqual(tree(second), baseline)

    def test_approved_domains_are_independent(self):
        self.approve("network")
        build(self.root, self.out)
        first = tree(self.out)
        self.approve("execution-environments")
        both = self.work / "both"
        build(self.root, both)
        published = tree(both)
        selected = ("network", "execution-environments")
        routes = {v["route"] + "index.html" for domain in selected for v in DOMAINS[domain]["langs"].values()}
        self.assertEqual(set(published), set(BASE_FILES.values()) | routes | {"sitemap.xml"})
        self.assertEqual(published["network/index.html"], first["network/index.html"])
        self.assertEqual(published["pt-br/network/index.html"], first["pt-br/network/index.html"])
        self.assertIn(b"execution-environments/", published["index.html"])
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        self.assertEqual({e.text for e in ET.parse(both / "sitemap.xml").findall(".//s:loc", ns)},
                         {BASE, *(BASE + v["route"] for domain in selected for v in DOMAINS[domain]["langs"].values())})
        self.review("execution-environments")
        restored = self.work / "restored"
        build(self.root, restored)
        self.assertEqual(tree(restored), first)
        # Releasing only the second domain must not advertise the first.
        self.review("network")
        self.approve("execution-environments")
        only_env = self.work / "only-env"
        build(self.root, only_env)
        self.assertFalse((only_env / "network").exists())
        home = Page(only_env / "index.html")
        self.assertFalse(home.select("a", href="network/"))
        self.assertTrue(home.select("a", href="execution-environments/"))

    def test_mixed_preview_is_noindex_for_every_domain(self):
        self.approve("network")
        build(self.root, self.out, preview=True, wiki_output=self.wiki)
        self.assertFalse((self.out / "sitemap.xml").exists())
        for domain, cfg in DOMAINS.items():
            for lang, c, p, page in self.pages(domain):
                self.assertTrue(page.select("meta", name="robots", content="noindex, nofollow"))
                self.assertTrue(page.select("aside"))
                self.assertEqual([a.get("id") for a in page.select("h2")], list(cfg["anchors"]))
                self.assertEqual(page.select("link", rel="canonical")[0]["href"], BASE + c["route"])
                self.assertEqual({a["hreflang"]: a["href"] for a in page.select("link", rel="alternate")},
                                 {k: BASE + v["route"] for k, v in cfg["langs"].items()})
                self.assertEqual(page.select("html")[0]["lang"], lang)
                self.assertTrue((self.wiki / cfg["wiki"][lang]).read_bytes().endswith(
                    (self.root / source_path(lang, domain)).read_bytes()))

    def test_both_languages_required_for_each_approval(self):
        self.approve("network")
        self.approve("execution-environments")
        config = self.read_config()
        del config["domains"]["execution-environments"]["approved_sha256"]["pt-BR"]
        self.write_config(config)
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_second_domain_changed_after_approval_fails_before_write(self):
        self.approve("network")
        self.approve("execution-environments")
        p = self.root / source_path("pt-BR", "execution-environments")
        p.write_bytes(p.read_bytes() + b"\nUnapproved change.\n")
        with self.assertRaisesRegex(ValueError, "changed after approval"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_manifest_rejects_missing_unknown_duplicate_or_unapproved_digest(self):
        original = self.read_config()
        for mode in ("missing", "unknown", "review-digest", "legacy", "duplicate"):
            config = json.loads(json.dumps(original))
            if mode == "missing":
                del config["domains"]["execution-environments"]
            elif mode == "unknown":
                config["domains"]["../secret"] = config["domains"]["network"]
            elif mode == "review-digest":
                config["domains"]["execution-environments"]["approved_sha256"] = {"en": "fake"}
            elif mode == "legacy":
                config = {"schema": 1, "status": "approved", "approved_sha256": {}}
            self.write_config(config)
            if mode == "duplicate":
                self.manifest.write_text(self.manifest.read_text().replace(
                    '"schema": 2', '"schema": 1, "schema": 2', 1))
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                build(self.root, self.out)
            self.assertFalse(self.out.exists())

    def test_all_domain_approval_combinations_publish_only_selected_routes(self):
        # Each domain must remain independent, including future allowlisted domains.
        reference_pages = {}
        for size in range(len(DOMAINS) + 1):
            for selected in combinations(DOMAINS, size):
                with self.subTest(selected=selected):
                    for domain in DOMAINS:
                        self.review(domain)
                    for domain in selected:
                        self.approve(domain)
                    out = self.work / ("subset-" + "-".join(selected))
                    result = build(self.root, out)
                    published = tree(out)
                    expected = set(BASE_FILES.values())
                    if selected:
                        expected.add("sitemap.xml")
                    for domain in selected:
                        expected.update(v["route"] + "index.html" for v in DOMAINS[domain]["langs"].values())
                    self.assertEqual(set(published), expected)
                    self.assertEqual(result, "approved-release" if selected else "baseline-only")
                    if not selected:
                        self.assertEqual(published, {d: (self.root / s).read_bytes() for s, d in BASE_FILES.items()})
                    home = Page(out / "index.html")
                    for domain, cfg in DOMAINS.items():
                        for lang, c in cfg["langs"].items():
                            route = c["route"]
                            path = route + "index.html"
                            self.assertEqual(bool(home.select("a", href=route)), domain in selected)
                            if domain not in selected:
                                self.assertNotIn(path, published)
                                continue
                            if path in reference_pages:
                                self.assertEqual(published[path], reference_pages[path])
                            else:
                                reference_pages[path] = published[path]
                            page = Page(out / path)
                            self.assertFalse(page.select("meta", name="robots"))
                            self.assertEqual(page.select("link", rel="canonical")[0]["href"], BASE + route)
                            self.assertEqual(page.select("meta", name="editorial-source-sha256")[0]["content"],
                                             digest((self.root / source_path(lang, domain)).read_bytes()))
                    if selected:
                        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
                        self.assertEqual({e.text for e in ET.parse(out / "sitemap.xml").findall(".//s:loc", ns)},
                                         {BASE, *(BASE + v["route"] for domain in selected
                                                  for v in DOMAINS[domain]["langs"].values())})

    def test_third_domain_review_and_withdrawal_preserve_two_domain_release(self):
        self.approve("network")
        self.approve("execution-environments")
        build(self.root, self.out)
        baseline = tree(self.out)
        domain = "container-isolation"
        p = self.root / source_path("en", domain)
        p.write_bytes(p.read_bytes() + b"\nReview-only edit.\n")
        edited = self.work / "edited"
        build(self.root, edited)
        self.assertEqual(tree(edited), baseline)
        self.approve(domain)
        both = self.work / "all"
        build(self.root, both)
        self.assertEqual(len(tree(both)), len(baseline) + 2)
        for path, data in baseline.items():
            if path not in ("index.html", "sitemap.xml"):
                self.assertEqual(tree(both)[path], data)
        self.review(domain)
        restored = self.work / "restored"
        build(self.root, restored)
        self.assertEqual(tree(restored), baseline)

    def test_fourth_domain_review_and_withdrawal_preserve_three_domain_release(self):
        domain = "engine-communication"
        for existing in DOMAINS:
            self.review(existing)
        for existing in ("network", "execution-environments", "container-isolation"):
            self.approve(existing)
        build(self.root, self.out)
        baseline = tree(self.out)
        self.assertEqual(len(baseline), len(BASE_FILES) + 7)
        for lang in DOMAINS[domain]["langs"]:
            p = self.root / source_path(lang, domain)
            p.write_bytes(p.read_bytes() + b"\nReview-only edit.\n")
        edited = self.work / "edited"
        build(self.root, edited)
        self.assertEqual(tree(edited), baseline)
        self.approve(domain)
        all_domains = self.work / "all"
        build(self.root, all_domains)
        published = tree(all_domains)
        self.assertEqual(len(published), len(baseline) + 2)
        for path, data in baseline.items():
            if path not in ("index.html", "sitemap.xml"):
                self.assertEqual(published[path], data)
        self.review(domain)
        restored = self.work / "restored"
        build(self.root, restored)
        self.assertEqual(tree(restored), baseline)

    def test_fifth_domain_review_and_withdrawal_preserve_four_domain_release(self):
        domain = "persistence-state"
        for existing in DOMAINS:
            self.review(existing)
        for existing in ("network", "execution-environments", "container-isolation", "engine-communication"):
            self.approve(existing)
        build(self.root, self.out)
        baseline = tree(self.out)
        self.assertEqual(len(baseline), len(BASE_FILES) + 9)
        for lang in DOMAINS[domain]["langs"]:
            p = self.root / source_path(lang, domain)
            p.write_bytes(p.read_bytes() + b"\nReview-only edit.\n")
        edited = self.work / "edited"
        build(self.root, edited)
        self.assertEqual(tree(edited), baseline)
        self.approve(domain)
        all_domains = self.work / "all"
        build(self.root, all_domains)
        published = tree(all_domains)
        self.assertEqual(len(published), len(baseline) + 2)
        for path, data in baseline.items():
            if path not in ("index.html", "sitemap.xml"):
                self.assertEqual(published[path], data)
        self.review(domain)
        restored = self.work / "restored"
        build(self.root, restored)
        self.assertEqual(tree(restored), baseline)

    def test_sixth_domain_review_and_withdrawal_preserve_five_domain_release(self):
        domain = "observability-traceability"
        for existing in DOMAINS:
            self.review(existing)
        for existing in ("network", "execution-environments", "container-isolation",
                         "engine-communication", "persistence-state"):
            self.approve(existing)
        build(self.root, self.out)
        baseline = tree(self.out)
        self.assertEqual(len(baseline), len(BASE_FILES) + 11)
        for lang in DOMAINS[domain]["langs"]:
            p = self.root / source_path(lang, domain)
            p.write_bytes(p.read_bytes() + b"\nReview-only edit.\n")
        edited = self.work / "edited"
        build(self.root, edited)
        self.assertEqual(tree(edited), baseline)
        self.approve(domain)
        all_domains = self.work / "all"
        build(self.root, all_domains)
        published = tree(all_domains)
        self.assertEqual(len(published), len(baseline) + 2)
        for path, data in baseline.items():
            if path not in ("index.html", "sitemap.xml"):
                self.assertEqual(published[path], data)
        self.review(domain)
        restored = self.work / "restored"
        build(self.root, restored)
        self.assertEqual(tree(restored), baseline)

    def test_new_domain_approvals_and_withdrawals_preserve_five_domain_release(self):
        new_domains = ("governance-authority", "contextual-intelligence")
        for domain in ("network", "execution-environments", "container-isolation",
                       "engine-communication", "persistence-state"):
            self.approve(domain)
        build(self.root, self.out)
        baseline = tree(self.out)
        self.assertEqual(len(baseline), len(BASE_FILES) + 11)
        for domain in new_domains:
            for lang in DOMAINS[domain]["langs"]:
                p = self.root / source_path(lang, domain)
                p.write_bytes(p.read_bytes() + b"\nReview-only edit.\n")
        edited = self.work / "edited"
        build(self.root, edited)
        self.assertEqual(tree(edited), baseline)
        for selected in (new_domains[:1], new_domains[1:], new_domains):
            with self.subTest(selected=selected):
                for domain in selected:
                    self.approve(domain)
                released = self.work / ("released-" + "-".join(selected))
                build(self.root, released)
                published = tree(released)
                self.assertEqual(len(published), len(baseline) + 2 * len(selected))
                for path, data in baseline.items():
                    if path not in ("index.html", "sitemap.xml"):
                        self.assertEqual(published[path], data)
                for domain in selected:
                    self.review(domain)
                restored = self.work / ("restored-" + "-".join(selected))
                build(self.root, restored)
                self.assertEqual(tree(restored), baseline)

    def test_every_domain_requires_exact_pair_before_any_output(self):
        for domain in DOMAINS:
            self.approve(domain)
        for domain in DOMAINS:
            p = self.root / source_path("pt-BR", domain)
            original = p.read_bytes()
            with self.subTest(domain=domain):
                p.write_bytes(original + b"\nChanged after approval.\n")
                with self.assertRaisesRegex(ValueError, "changed after approval"):
                    build(self.root, self.out)
                self.assertFalse(self.out.exists())
                p.write_bytes(original)
                config = self.read_config()
                saved = config["domains"][domain]["approved_sha256"].pop("en")
                self.write_config(config)
                with self.assertRaisesRegex(ValueError, "changed after approval"):
                    build(self.root, self.out, preview=True)
                self.assertFalse(self.out.exists())
                config["domains"][domain]["approved_sha256"]["en"] = saved
                self.write_config(config)

    def test_domain_configuration_has_unique_routes_and_wiki_pages(self):
        routes = [v["route"] for cfg in DOMAINS.values() for v in cfg["langs"].values()]
        wiki = [name for cfg in DOMAINS.values() for name in cfg["wiki"].values()]
        self.assertEqual(len(routes), len(set(routes)))
        self.assertEqual(len(wiki), len(set(wiki)))
        for domain, cfg in DOMAINS.items():
            self.assertEqual(set(cfg["langs"]), {"en", "pt-BR"})
            self.assertEqual(set(cfg["wiki"]), {"en", "pt-BR"})
            self.assertEqual(len(cfg["anchors"]), len(set(cfg["anchors"])))
            for lang, c in cfg["langs"].items():
                self.assertEqual(c["route"], ("" if lang == "en" else "pt-br/") + domain + "/")
                self.assertEqual(source_path(lang, domain).as_posix(),
                                 f"docs/public/knowledge/{domain}/{lang}.md")

    def test_invalid_home_marker_fails_before_writing_release(self):
        self.approve("network")
        p = self.root / "docs/site/index.html"
        s = p.read_text()
        marker = '    <section class="section demo wrap" id="demo">'
        self.assertEqual(s.count(marker), 1)
        p.write_text(s.replace(marker, '<section id="demo">'))
        with self.assertRaisesRegex(ValueError, "navigation placement"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())

    def test_review_domain_disclosure_gate_is_also_enforced(self):
        self.approve("network")
        p = self.root / source_path("en", "execution-environments")
        p.write_bytes(p.read_bytes() + b"\nPrivate address 192.168.0.5.\n")
        with self.assertRaisesRegex(ValueError, "Potential private detail"):
            build(self.root, self.out)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
