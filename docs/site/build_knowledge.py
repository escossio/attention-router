"""Build the existing Pages site, with a strictly allowlisted knowledge section.

Review builds do not enter the deploy artifact. Each allowlisted domain needs
its own approval with both editorial source digests for Pages publication.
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
# Domain configuration is code-owned, never accepted from arbitrary manifest paths.
ENVIRONMENT_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "execution-environments/",
        "other": "../pt-br/execution-environments/",
        "title": "Logical architecture and execution environments | Attention Router",
        "description": "Attention Router logical responsibilities, execution environments, isolation, portable deployment and reproducible contract tests.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/execution-environments/",
        "other": "../../execution-environments/",
        "title": "Arquitetura lógica e ambientes de execução | Attention Router",
        "description": "Responsabilidades lógicas, ambientes de execução, isolamento, implantação portátil e testes reproduzíveis do Attention Router.",
    },
}
CONTAINER_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "container-isolation/",
        "other": "../pt-br/container-isolation/",
        "title": "Containerization and component isolation | Attention Router",
        "description": "Attention Router container contracts, process privileges, network and socket boundaries, persistent state and lifecycle evidence.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/container-isolation/",
        "other": "../../container-isolation/",
        "title": "Containerização e isolamento de componentes | Attention Router",
        "description": "Contratos de containers, privilégios de processos, fronteiras de rede e sockets, estado persistente e evidências de ciclo de vida do Attention Router.",
    },
}
COMMUNICATION_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "engine-communication/",
        "other": "../pt-br/engine-communication/",
        "title": "Inter-engine communication and contracts | Attention Router",
        "description": "Attention Router engine boundaries, provider-neutral message contracts, authenticated admission, dispatch, authority and reproducible interoperability tests.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/engine-communication/",
        "other": "../../engine-communication/",
        "title": "Comunicação entre motores e contratos | Attention Router",
        "description": "Fronteiras entre motores, contratos neutros de mensagens, admissão autenticada, dispatch, autoridade e testes reproduzíveis de interoperabilidade do Attention Router.",
    },
}
PERSISTENCE_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "persistence-state/",
        "other": "../pt-br/persistence-state/",
        "title": "Persistence and state management | Attention Router",
        "description": "Attention Router durable state, transactions, artifact storage, contextual validity, recovery evidence and reproducible persistence tests.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/persistence-state/",
        "other": "../../persistence-state/",
        "title": "Persistência e gestão de estado | Attention Router",
        "description": "Estado durável, transações, armazenamento de artefatos, validade contextual, evidência de recuperação e testes reproduzíveis do Attention Router.",
    },
}
OBSERVABILITY_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "observability-traceability/",
        "other": "../pt-br/observability-traceability/",
        "title": "Observability and traceability | Attention Router",
        "description": "Attention Router telemetry contracts, native tracing, evidence provenance, contextual performance and reproducible observability tests.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/observability-traceability/",
        "other": "../../observability-traceability/",
        "title": "Observabilidade e rastreabilidade | Attention Router",
        "description": "Contratos de telemetria, tracing nativo, proveniência de evidências, desempenho contextual e testes reproduzíveis de observabilidade do Attention Router.",
    },
}
GOVERNANCE_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "governance-authority/",
        "other": "../pt-br/governance-authority/",
        "title": "Governance and authority | Attention Router",
        "description": "Attention Router identity, tenant boundaries, policy, human approval, consent, revocation and reproducible authority contracts.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/governance-authority/",
        "other": "../../governance-authority/",
        "title": "Governança e autoridade | Attention Router",
        "description": "Identidade, fronteiras de tenant, políticas, aprovação humana, consentimento, revogação e contratos reproduzíveis de autoridade do Attention Router.",
    },
}
CONTEXT_LANGS = {
    "en": {
        **LANGS["en"],
        "route": "contextual-intelligence/",
        "other": "../pt-br/contextual-intelligence/",
        "title": "Contextual intelligence | Attention Router",
        "description": "Andy contextual models, evidence provenance, temporal hypotheses, retrieval, revocation and reproducible contextual intelligence contracts.",
    },
    "pt-BR": {
        **LANGS["pt-BR"],
        "route": "pt-br/contextual-intelligence/",
        "other": "../../contextual-intelligence/",
        "title": "Inteligência contextual | Attention Router",
        "description": "Modelos contextuais da Andy, proveniência de evidências, hipóteses temporais, recuperação, revogação e contratos reproduzíveis de inteligência contextual.",
    },
}
DOMAINS = {
    "network": {
        "langs": LANGS,
        "anchors": ANCHORS,
        "home_topic": "Network placement, physical reference architecture",
        "home_labels": {"en": "Network architecture (EN)", "pt-BR": "Arquitetura de rede (PT-BR)"},
        "wiki": {
            "en": "Infrastructure-Network-architecture.md",
            "pt-BR": "Infraestrutura-Redes-e-comunicação.md",
        },
    },
    "execution-environments": {
        "langs": ENVIRONMENT_LANGS,
        "anchors": ("logical-responsibilities", "execution-environments", "isolation-and-authority",
                    "isolation-evidence", "reproducible-contracts", "portability-and-open-gates", "sources"),
        "home_topic": "Logical responsibilities, execution environments",
        "home_labels": {"en": "Execution environments (EN)", "pt-BR": "Ambientes de execução (PT-BR)"},
        "wiki": {
            "en": "Infrastructure-Logical-architecture.md",
            "pt-BR": "Infraestrutura-Arquitetura-lógica.md",
        },
    },
    "container-isolation": {
        "langs": CONTAINER_LANGS,
        "anchors": ("container-first", "process-privileges", "network-and-sockets",
                    "persistent-state", "artifact-and-lifecycle", "reproducible-contracts",
                    "open-gates-and-sources"),
        "home_topic": "Containerization and component isolation",
        "home_labels": {"en": "Container isolation (EN)", "pt-BR": "Isolamento de containers (PT-BR)"},
        "wiki": {
            "en": "Infrastructure-Container-isolation.md",
            "pt-BR": "Infraestrutura-Containers-e-ambientes.md",
        },
    },
    "engine-communication": {
        "langs": COMMUNICATION_LANGS,
        "anchors": ("communication-boundaries", "neutral-message-contract", "authenticated-admission",
                    "canonical-dispatch", "authority-and-delivery", "reproducible-contracts",
                    "evidence-and-open-gates"),
        "home_topic": "Inter-engine communication and contracts",
        "home_labels": {"en": "Engine communication (EN)", "pt-BR": "Comunicação entre motores (PT-BR)"},
        "wiki": {
            "en": "Attention-Router-Inter-engine-communication.md",
            "pt-BR": "Attention-Router-Contratos-e-APIs.md",
        },
    },
    "persistence-state": {
        "langs": PERSISTENCE_LANGS,
        "anchors": ("state-and-migrations", "transactional-consistency", "artifact-storage",
                    "evidence-and-epoch", "recovery-and-custody", "reproducible-contracts",
                    "evidence-and-open-gates"),
        "home_topic": "Persistence and state management",
        "home_labels": {"en": "Persistence and state (EN)", "pt-BR": "Persistência e estado (PT-BR)"},
        "wiki": {
            "en": "Infrastructure-Persistence-and-state.md",
            "pt-BR": "Infraestrutura-PostgreSQL.md",
        },
    },
    "observability-traceability": {
        "langs": OBSERVABILITY_LANGS,
        "anchors": ("evidence-sources", "instrumentation-and-privacy", "native-trace-relations",
                    "operational-graph", "context-performance-and-coverage", "reproducible-contracts",
                    "evidence-and-open-gates"),
        "home_topic": "Observability and traceability",
        "home_labels": {"en": "Observability (EN)", "pt-BR": "Observabilidade (PT-BR)"},
        "wiki": {
            "en": "Infrastructure-Observability-and-traceability.md",
            "pt-BR": "Infraestrutura-OpenTelemetry.md",
        },
    },
    "governance-authority": {
        "langs": GOVERNANCE_LANGS,
        "anchors": ("authority-boundaries", "identity-tenancy", "capabilities-policy",
                    "execution-approval", "consent-revocation", "governance-records",
                    "evidence-reproduction", "limits"),
        "home_topic": "Governance and authority",
        "home_labels": {"en": "Governance and authority (EN)", "pt-BR": "Governança e autoridade (PT-BR)"},
        "wiki": {
            "en": "Governance-Authority-and-control.md",
            "pt-BR": "Governança-Autoridade-e-controle.md",
        },
    },
    "contextual-intelligence": {
        "langs": CONTEXT_LANGS,
        "anchors": ("context-models", "identity-and-evidence", "temporal-hypotheses",
                    "retrieval-and-relevance", "revocation-and-delivery", "dated-evidence",
                    "reproducible-contracts", "evidence-and-open-gates"),
        "home_topic": "Contextual intelligence",
        "home_labels": {"en": "Contextual intelligence (EN)", "pt-BR": "Inteligência contextual (PT-BR)"},
        "wiki": {
            "en": "Context-Intelligence-and-memory.md",
            "pt-BR": "Contexto-Inteligência-e-memória.md",
        },
    },
}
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


def source_path(lang: str, domain: str = "network") -> Path:
    if domain not in DOMAINS or lang not in DOMAINS[domain]["langs"]:
        raise ValueError("Unknown editorial domain or language")
    return KNOWLEDGE / domain / f"{lang}.md"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ArticleRenderer(mistune.HTMLRenderer):
    def __init__(self, anchors):
        super().__init__(escape=True)
        self.anchors = anchors
        self.section = 0

    def heading(self, text: str, level: int, **attrs) -> str:
        if level == 2:
            if self.section >= len(self.anchors):
                raise ValueError("Unexpected heading in approved article layout")
            attrs["id"] = self.anchors[self.section]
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


def article_html(source: bytes, domain: str = "network") -> str:
    text = source.decode("utf-8")
    anchors = DOMAINS[domain]["anchors"]
    renderer = ArticleRenderer(anchors)
    article = mistune.create_markdown(renderer=renderer, plugins=["table"])(text)
    audit = SourceAudit()
    audit.feed(article)
    if audit.h1 != 1 or audit.h2 != len(anchors) or audit.links < 10:
        raise ValueError("Article structure or evidence references incomplete")
    if PRIVATE_PATTERNS.search(text) or PRIVATE_PATTERNS.search(" ".join(audit.visible)):
        raise ValueError("Potential private detail in article; manual review required")
    return article


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate publication manifest key")
        result[key] = value
    return result


def load_sources(root: Path):
    config = json.loads((root / MANIFEST).read_text(encoding="utf-8"),
                        object_pairs_hook=unique_keys)
    if (not isinstance(config, dict) or set(config) != {"schema", "domains"}
            or type(config["schema"]) is not int or config["schema"] != 2
            or not isinstance(config["domains"], dict)
            or set(config["domains"]) != set(DOMAINS)):
        raise ValueError("Invalid publication manifest")
    results = {}
    for domain, domain_config in DOMAINS.items():
        entry = config["domains"][domain]
        if not isinstance(entry, dict) or set(entry) != {"status", "approved_sha256"}:
            raise ValueError("Invalid domain manifest")
        sources = {lang: (root / source_path(lang, domain)).read_bytes()
                   for lang in domain_config["langs"]}
        hashes = {lang: digest(data) for lang, data in sources.items()}
        if entry["status"] == "review":
            if entry["approved_sha256"] != {}:
                raise ValueError("Review manifest must not carry approvals")
        elif entry["status"] == "approved":
            if entry["approved_sha256"] != hashes:
                raise ValueError("Editorial source changed after approval; review again")
        else:
            raise ValueError("Unknown publication state")
        rendered = {lang: article_html(source, domain) for lang, source in sources.items()}
        results[domain] = (entry["status"], sources, hashes, rendered)
    return results


def ensure_empty_output(root: Path, output: Path) -> Path:
    output = output.resolve()
    if output == root or output in root.parents or any(output == root / p or (root / p) in output.parents for p in ("docs", ".git", ".github")):
        raise ValueError("Output must be isolated from versioned sources")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Output must be empty; never overwrite a previous site")
    return output


def render_page(lang: str, article: str, sha: str, preview: bool,
                domain: str = "network") -> str:
    langs = DOMAINS[domain]["langs"]
    cfg = langs[lang]
    other_lang = "pt-BR" if lang == "en" else "en"
    alternates = "\n".join(f'<link rel="alternate" hreflang="{lang_code}" href="{BASE}{v["route"]}">' for lang_code, v in langs.items())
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
<main class="knowledge">{notice}{article}</main><footer class="wrap knowledge-footer"><a href="{REPO}/blob/main/{source_path(lang, domain).as_posix()}">{cfg['source_label']}</a><span>SHA-256: <code>{sha}</code></span></footer></body></html>'''


def add_home_navigation(index: str, preview: bool, selected: tuple[str, ...]) -> str:
    marker = "    <section class=\"section demo wrap\" id=\"demo\">"
    if index.count(marker) != 1:
        raise ValueError("Existing site changed; review navigation placement")
    topics = [DOMAINS[domain]["home_topic"] for domain in selected]
    description = ", ".join([topics[0], *(topic[0].lower() + topic[1:] for topic in topics[1:]),
                             "trust boundaries and dated engineering evidence."])
    links = []
    for domain in selected:
        cfg = DOMAINS[domain]
        for lang, lang_config in cfg["langs"].items():
            primary = " primary" if not links else ""
            language = f' lang="{lang}"' if lang != "en" else ""
            label = html.escape(cfg["home_labels"][lang])
            links.append(f'<a class="button{primary}" href="{lang_config["route"]}"{language}>{label}</a>')
    links.append(f'<a class="button" href="{REPO}/wiki">Engineering Wiki</a>')
    section = (
        '    <section class="section wrap" id="technical-knowledge"><p class="eyebrow">ENGINEERING KNOWLEDGE</p>'
        '<h2>Explore the system from the infrastructure up.</h2>'
        f'<p class="copy">{html.escape(description)}</p><div class="actions">{"".join(links)}</div></section>\n'
    )
    result = index.replace(marker, section + marker, 1)
    if preview:
        result = result.replace("</head>", '<meta name="robots" content="noindex, nofollow"></head>', 1)
    return result


def write_sitemap(output: Path, selected: tuple[str, ...]):
    ns = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", ns)
    tree = ET.Element(f"{{{ns}}}urlset")
    routes = [cfg["route"] for domain in selected for cfg in DOMAINS[domain]["langs"].values()]
    for route in ["", *routes]:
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
    domains = load_sources(root)
    selected = tuple(domain for domain, result in domains.items()
                     if preview or result[0] == "approved")
    # All inputs are validated before the first write. Unknown files are never copied.
    for src in BASE_FILES:
        if not (root / src).is_file():
            raise FileNotFoundError(src)
    index_html = None
    if selected:
        index_html = add_home_navigation(
            (root / "docs/site/index.html").read_text(encoding="utf-8"), preview, selected)
    for src, dst in BASE_FILES.items():
        dest = output / dst
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / src, dest)
    if not selected:
        return "baseline-only"
    (output / "index.html").write_text(index_html, encoding="utf-8")
    for domain in selected:
        _, sources, hashes, rendered = domains[domain]
        for lang, cfg in DOMAINS[domain]["langs"].items():
            dest = output / cfg["route"] / "index.html"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(render_page(lang, rendered[lang], hashes[lang], preview, domain),
                            encoding="utf-8")
        if wiki_output is not None:
            wiki_output.mkdir(parents=True, exist_ok=True)
            for lang, data in sources.items():
                notice = DOMAINS[domain]["langs"][lang]["notice"]
                page = DOMAINS[domain]["wiki"][lang]
                (wiki_output / page).write_bytes(
                    f"> **{notice}**\n> SHA-256: `{hashes[lang]}`\n\n".encode() + data)
    if not preview:
        write_sitemap(output, selected)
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
