# Domain Docs

Layout: **single-context**.

- `CONTEXT.md` at the repo root is the project glossary. Read it before naming anything; use its vocabulary, respect its `_Avoid_` lists.
- `docs/adr/` holds architectural decisions, numbered sequentially. Read the ADRs that touch the area you are changing.
- `docs/product-analysis-framework.md` — the five-layer observation framework used for product analysis.
- `docs/sources.md` — the industry-source whitelist and its accessibility tiers.
- `docs/samples/` — real JD samples used to calibrate the pipeline.

Rules for consumers:

- `CONTEXT.md` is a glossary only. Do not put specs, roadmaps or implementation notes in it.
- If code and `CONTEXT.md` disagree, surface the contradiction instead of silently picking one.
- New terms go into `CONTEXT.md` the moment they are resolved, not batched at the end.
