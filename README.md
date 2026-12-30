# Moroccan Legal Evidence Search

Ask a question in Arabic or French. This local Python app checks reviewed legal passages against the date you ask about. It cites supporting text or tells you when the evidence is insufficient.

**For private research only.** Coverage may be incomplete or outdated. This tool does not provide legal advice.

## Run

Requires Python 3.10+; there are no third-party packages.

```sh
python3 -m src.web
```

Open `http://127.0.0.1:8000`. The server binds only to loopback; do not expose or forward the port publicly. `LEGAL_STORE` optionally selects a local JSON persistence file (default `data/legal-store.json`, ignored by Git). `PORT` selects the local port.

<details>
<summary>Evidence, retrieval and development</summary>

### Evidence and retrieval

With no external retrieval configured, only manually reviewed/approved local evidence can support a response. An unsupported question receives an explicit abstention. There is no built-in LLM, broad crawling, automatic source fetch, or hardcoded legal answer. To connect a trusted retrieval gateway, set `LEGAL_RETRIEVAL_ENDPOINT` to its private HTTP POST endpoint. It receives `{"question":"..."}` and must return `{"evidence":[...]}` using the `Evidence` and claim fields in `src/application.py`. The app rejects results outside the exact frozen inventory, source-incompatible evidence classes, unbound translations, and claims without explicit subject and match metadata; it does not persist live results. Configure only a gateway that can substantiate those declarations; this does not make the app independently verify documents. Gateway connectivity, source extraction, rights, legal authority and model/retrieval accuracy have not been validated here.

Source management accepts owner-entered passage metadata for one of the frozen 23 Official catalog URLs. The verification checkbox is an owner declaration, not a technical verification guarantee. Candidate submission does not add the document to the collection; explicit approval is required. A source listing permits consideration only, not proof of authenticity, authority, currency or reuse rights. The Library of Congress entry is treated only as a US research guide; its links are not authorized. Bills, judgments, datasets and other evidence classes remain distinct. Judgment evidence requires a court, case reference and decision date, which remain visible with the cited passage.

Answers disclose source dates and any declared currentness as owner-declared and unverified. Potentially relevant reviewed update candidates can warn next to an answer without modifying its stored snapshot. Live passage lineage lookup and answer snapshots remain scoped to the active in-memory conversation; no cross-conversation archive or profile is used.

All sample/synthetic material in tests is explicitly fictional and must not be used as Moroccan law.

## Stage one reference PDF for review

Put a locally obtained PDF and its JSON manifest in the Git-ignored `data/raw/` directory. Use this example as a template only; it does not identify a real document or grant permission:

```json
{
  "source_url": "https://www.sgg.gov.ma/",
  "document_url": "https://www.sgg.gov.ma/example/replace-me.pdf",
  "title": "Replace with the document's original title",
  "publication_date": "2025-01-15",
  "document_id": "Replace with the official identifier or version",
  "permission_status": "confirmed",
  "permission_basis": "Replace with the applicable reuse terms or recorded authorization"
}
```

Only declare `confirmed` after checking permission for your intended use. `source_url` must match a Moroccan institutional entry in the frozen catalog; `document_url` must be an HTTPS locator on that catalog host. Off-host documents are out of scope for this first slice.

```sh
python3 -m src.reference_intake data/raw/manifest.json data/raw/document.pdf
```

The command prints the path to a `pending_review` JSON record under `data/processed/reference-review/`, also ignored by Git. The record contains the manifest and a SHA-256 fingerprint of the local PDF. Keep the original PDF for the next step: intake does not copy it, fetch URLs, verify authenticity or reuse rights, parse pages, or add anything to search.

## Development

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
```

The app and test boundary are in `src/application.py`; the local browser interface is `src/web.py`. See `docs/agents/` for the approved tracker and domain conventions.

</details>
