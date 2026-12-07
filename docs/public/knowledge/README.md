# Reviewed public technical knowledge

This directory is the editorial source for an allowlisted, bilingual technical section of the existing Pages site. It does not replace versioned contracts, tests, ADRs or operational records. The Wiki is a separate Git repository and a complementary presentation, not an independent source of technical claims.

- `network/en.md` and `network/pt-BR.md`: editorial pair; review translation equivalence and evidence scope together.
- `publication.json`: initial state `review`. The deployable site remains the existing baseline. A preview is generated outside the deploy artifact. No new Pages route or sitemap is advertised in this state.
- `docs/site/build_knowledge.py`: only the declared article pair and the existing site files are allowed into the build. No Wiki fetch, no recursive docs copy, no remote writes. Output directories must be empty.

From a clean checkout, using an isolated Python environment with `docs/site/knowledge-requirements.txt` installed:

```sh
python -m unittest discover -s docs/site -p test_knowledge.py -v
python docs/site/build_knowledge.py --output _knowledge_preview --preview --wiki-output _wiki_preview
python docs/site/build_knowledge.py --output _site
```

Review the rendered HTML, both translations, cited evidence, and disclosure safety. Validate the existing site with real assets and run the repository's checks. Do not publish preview directories. In a separate explicitly approved change, record `status: approved` and the SHA-256 digests of both exact Markdown files in `approved_sha256` keyed by `en` and `pt-BR`. Changes to either article invalidate that approval. The manifest is a consistency gate, not a signature or a substitute for branch review. Do not approve a translation merely because its section count matches.

Once approved, the assembler adds both pages, their reciprocal language links, home navigation and sitemap to `_site`. Verify deploy output, HTTP, headers, links and index eligibility before adding live Pages routes to README or Wiki. This does not guarantee indexing. Preserve the existing protected-branch and Pages deployment environment rules. A Wiki projection is review-only and must be reconciled with its current revision, navigation and permissions separately; no automatic Wiki credentials or pushes are introduced. A basic private-pattern scan is not a comprehensive disclosure or secret audit.

## Evidence and independent reproducibility

Apply the bottom-up engineering approach to every editorial domain. Classify each claim by what was documented, implemented, tested, integrated, demonstrated and operationally validated. These dimensions are independent, not a single maturity score. State whether the input, environment, components and observed effects are real, synthetic, simulated or unavailable for verification. An illustrative demo is not an executable test; an executable test with fixtures is not a live-service test.

For each claim, record the exact source/revision, scope, environment, preconditions, acceptance criteria, observed result, limits, and a third-party reproduction procedure where available. Distinguish a documented procedure from one reproduced in a clean checkout. If raw evidence is private or the exact procedure is not public, state that limitation rather than asserting independent reproducibility. Record failed and negative results, rollback, and incomplete gates. Keep private deployment inventory and secrets out of publication.

Internal controlled operational validation is first-party evidence, not independent or accredited certification. External evaluation may reproduce these protocols later; no certificate or third-party endorsement may be inferred from this publication.
