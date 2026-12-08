# Reviewed public technical knowledge

This directory is the editorial source for an allowlisted, bilingual technical section of the existing Pages site. It does not replace versioned contracts, tests, ADRs or operational records. The Wiki is a separate Git repository and a complementary presentation, not an independent source of technical claims.

- `network/`, `execution-environments/`, `container-isolation/`, `engine-communication/`, `persistence-state/` and `observability-traceability/`: each contains an `en.md` / `pt-BR.md` editorial pair. Review translation equivalence and evidence scope together. Adding a new domain requires a code-owned allowlist entry and a review-only manifest entry; preserve the approval entries of all existing domains exactly.
- `publication.json`: schema 2, with an explicit `domains` mapping and independent `status` / `approved_sha256` entries. Every code-allowlisted domain must have exactly one entry. Review entries carry no approvals. The migration from schema 1 preserves the network approval and both original digests exactly; schema 1 is no longer accepted by this renderer.
- `docs/site/build_knowledge.py`: a code-owned domain allowlist fixes source paths, routes, language metadata, section anchors and Wiki draft filenames. Only approved domains enter the public artifact, home navigation and sitemap. A review-only domain remains absent from that artifact; if no domains are approved the original site is copied unchanged. Preview output includes both approved and review domains with noindex/nofollow and no sitemap. No Wiki fetch, recursive docs copy or remote writes. Output directories must be empty.

From a clean checkout, using an isolated Python environment with `docs/site/knowledge-requirements.txt` installed:

```sh
python -m unittest discover -s docs/site -p test_knowledge.py -v
python docs/site/build_knowledge.py --output _knowledge_preview --preview --wiki-output _wiki_preview
python docs/site/build_knowledge.py --output _site
```

Review the rendered HTML, both translations, cited evidence, and disclosure safety. Validate the existing site with real assets and run the repository's checks. Do not publish preview directories. In a separate explicitly approved change, update only the reviewed domain entry under `domains`: record `status: approved` and the SHA-256 digests of both exact Markdown files in `approved_sha256` keyed by `en` and `pt-BR`. Changes to either article invalidate that domain approval. To withdraw publication of a domain, explicitly set that entry to `review` with an empty approval map. Preserve every unrelated domain entry. Use versioned source links for cross-domain evidence so that references do not depend on another domain remaining published. The manifest is a consistency gate, not a signature or a substitute for branch review. Do not approve a translation merely because its section count matches.

Once a domain is approved, the assembler adds its two pages, reciprocal language links and home navigation; the sitemap lists only approved routes. A malformed manifest, changed approved digest, invalid article structure or disclosure check failure aborts the build before any output is written, even for a review source. That fail-closed behavior blocks a new deployment, not the already published site. Do not silently drop a previously approved domain. Roll back a schema or domain-allowlist migration by reverting its renderer, tests and manifest together; never pair a renderer with a manifest from a different schema or domain set. Verify deploy output, HTTP, headers, links and index eligibility before adding live Pages routes to README or Wiki. This does not guarantee indexing. Preserve the existing protected-branch and Pages deployment environment rules. A Wiki projection is review-only and must be reconciled with its current revision, navigation and permissions separately; no automatic Wiki credentials or pushes are introduced. A basic private-pattern scan is not a comprehensive disclosure or secret audit.

## Evidence and independent reproducibility

Apply the bottom-up engineering approach to every editorial domain. Classify each claim by what was documented, implemented, tested, integrated, demonstrated and operationally validated. These dimensions are independent, not a single maturity score. State whether the input, environment, components and observed effects are real, synthetic, simulated or unavailable for verification. An illustrative demo is not an executable test; an executable test with fixtures is not a live-service test.

For each claim, record the exact source/revision, scope, environment, preconditions, acceptance criteria, observed result, limits, and a third-party reproduction procedure where available. Distinguish a documented procedure from one reproduced in a clean checkout. If raw evidence is private or the exact procedure is not public, state that limitation rather than asserting independent reproducibility. Record failed and negative results, rollback, and incomplete gates. Keep private deployment inventory and secrets out of publication.

Internal controlled operational validation is first-party evidence, not independent or accredited certification. External evaluation may reproduce these protocols later; no certificate or third-party endorsement may be inferred from this publication.
