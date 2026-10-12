# Morocco Legal RAG

A local workspace for organizing a future Morocco legal-source reference collection. This repository contains source material and planning documents only; it does not implement ingestion, scraping, retrieval, or a CMS integration.

## Source handling

`docs/sources/legal-source-catalog.html` is the supplied HTML catalog. It is an unreviewed source directory, not a validated database or legal authority. Preserve its source links, attribution and reuse caveats; verify jurisdiction, currency, provenance, licensing and legal reliability before relying on any entry. Do not execute embedded scripts or automatically fetch linked sites.

`docs/roadmap/technical-plan-roadmap.html` is a local copy of the existing technical-plan roadmap. Its original artifact remains unchanged elsewhere.

## Workspace map

- `docs/sources/`: source catalogs, references and their provenance notes.
- `docs/roadmap/`: project plans and architecture/roadmap documents.
- `data/raw/`: local original datasets; ignored by Git.
- `data/processed/`: reproducible or derived local datasets; ignored by Git.
- `src/`: future project code; currently no application is implemented.
- `tests/`: future automated tests.
- `assets/`: project-owned images and static assets.
- `exports/`: generated reports and exports; ignored by Git.

## Current scope

This is a local-only project on the internal Disque B APFS volume. It has no remote, deployment, automated download, or network-fetch behavior. Git tracking is limited to this workspace's documentation and source/planning files; private/local datasets and generated exports remain untracked.
