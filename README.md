# Morocco Legal QA — private local first release

A localhost-only Arabic/French legal-evidence Q&A workspace for private first-user testing. This is not legal advice, a public service, or a completeness/currentness guarantee. It never fabricates answers: if no eligible verified passage can support a question, it abstains. The user may separately opt in to saving a reviewed, short coverage topic; exact unanswered questions are never saved automatically.

## Run

Requires Python 3.10+; there are no third-party packages.

```sh
python3 -m src.web
```

Open `http://127.0.0.1:8000`. The server binds only to loopback; do not expose or forward the port publicly. `LEGAL_STORE` optionally selects a local JSON persistence file (default `data/legal-store.json`, ignored by Git). `PORT` selects the local port.

### Evidence and retrieval

With no external retrieval configured, only manually reviewed/approved local evidence can support a response. An unsupported question receives an explicit abstention. There is no built-in LLM, broad crawling, automatic source fetch, or hardcoded legal answer. To connect a trusted retrieval gateway, set `LEGAL_RETRIEVAL_ENDPOINT` to its private HTTP POST endpoint. It receives `{"question":"..."}` and must return `{"evidence":[...]}` using the `Evidence` and claim fields in `src/application.py`. The app rejects results outside the exact frozen inventory, source-incompatible evidence classes, unbound translations, and claims without explicit subject and match metadata; it does not persist live results. Configure only a gateway that can substantiate those declarations; this does not make the app independently verify documents. Gateway connectivity, source extraction, rights, legal authority and model/retrieval accuracy have not been validated here.

Source management accepts owner-entered passage metadata for one of the frozen 23 Official catalog URLs. The verification checkbox is an owner declaration, not a technical verification guarantee. Candidate submission does not add the document to the collection; explicit approval is required. A source listing permits consideration only, not proof of authenticity, authority, currency or reuse rights. The Library of Congress entry is treated only as a US research guide; its links are not authorized. Bills, judgments, datasets and other evidence classes remain distinct. Judgment evidence requires a court, case reference and decision date, which remain visible with the cited passage.

Answers disclose source dates and any declared currentness as owner-declared and unverified. Potentially relevant reviewed update candidates can warn next to an answer without modifying its stored snapshot. Answer snapshots and conversation facts live only in the active in-memory conversation and are not written to the permanent collection store; no cross-conversation archive or profile is used.

All sample/synthetic material in tests is explicitly fictional and must not be used as Moroccan law.

## Development

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
```

The app and test boundary are in `src/application.py`; the local browser interface is `src/web.py`. See `docs/agents/` for the approved tracker and domain conventions.
