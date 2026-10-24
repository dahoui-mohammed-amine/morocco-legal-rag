# Domain Docs

This repository is a single-context project. Engineering skills should consume its domain documentation as follows.

## Before exploring

- Read the root `GLOSSARY.md` when it exists; use its established vocabulary in issue titles, tests, and design discussions.
- Read relevant decisions in `docs/adr/` when that directory exists. Surface conflicts instead of silently overriding them.
- If these files are absent, proceed silently. Do not create them preemptively; create them lazily when domain terms are resolved or a significant trade-off is decided.

## Layout

- `GLOSSARY.md` at the repository root: project domain language only, without implementation detail.
- `docs/adr/`: accepted architectural decisions and their context.

This project has no monorepo or multiple bounded contexts; do not create a glossary map unless the architecture later genuinely becomes multi-context.
