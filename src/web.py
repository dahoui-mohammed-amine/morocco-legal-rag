from __future__ import annotations

from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs

from .application import Application, Claim, CLAIM_KINDS, EVIDENCE_CLASSES, Evidence, OFFICIAL_SOURCES


APP = Application(Path(os.getenv("LEGAL_STORE", "data/legal-store.json")))
CSRF_TOKEN = token_urlsafe(32)


def _hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(value)}">'


def _answer_history(conversation_id):
    answers = APP.conversation_answers(conversation_id)
    if not answers:
        return "<p>No answers in this active conversation.</p>"
    return "".join(
        f'<article><h3>{escape(answer.status)} — snapshot {escape(answer.snapshot_id)}</h3>'
        f'<pre>{escape(answer.answer)}</pre>'
        + "".join(f'<p>Warning: {escape(warning)}</p>' for warning in answer.warnings)
        + "</article>"
        for answer in answers
    )


def page(message="", conversation_id="local"):
    token = _hidden("csrf_token", CSRF_TOKEN)
    conversation = _hidden("conversation", conversation_id)
    sources = "".join(f'<option>{escape(url)}</option>' for url in sorted(OFFICIAL_SOURCES))
    classes = "".join(f'<option>{escape(value)}</option>' for value in EVIDENCE_CLASSES)
    claim_kinds = ", ".join(CLAIM_KINDS)
    candidates = "".join(
        f'<li>{escape(item.title)} — {escape(item.citation)} — {escape(item.source_date)} '
        f'[{escape(item.evidence_id)}] <form method="post">{token}{conversation}'
        f'{_hidden("approve", item.evidence_id)}<button>Approve exact candidate into permanent collection</button></form></li>'
        for item in APP.candidates()
    ) or "<li>No pending documents</li>"
    notices = "".join(
        f"<li>{escape(item)}</li>" for item in APP.notifications(conversation_id)
    ) or "<li>No update warnings in this conversation</li>"
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Morocco Legal QA — private local</title>
<style>body{{font:16px system-ui;max-width:850px;margin:2rem auto;padding:0 1rem;line-height:1.5}}textarea,input,select{{display:block;width:100%;padding:.6rem;margin:.3rem 0 1rem}}button{{padding:.6rem}}.notice{{background:#fff3cd;padding:1rem}}pre{{white-space:pre-wrap}}article{{border-top:1px solid #ccc}}</style>
<h1>Morocco Legal QA</h1><p class="notice">Private local testing only. Not legal advice. Sources may be incomplete or outdated. Live provider: {'configured' if os.getenv('LEGAL_RETRIEVAL_ENDPOINT') else 'not configured — unsupported questions abstain'}.</p>
<p>{escape(message)}</p><h2>Ask a question</h2><form method="post">{token}<input name="question" required placeholder="Question en français ou بالعربية"><input name="conversation" value="{escape(conversation_id)}" aria-label="Conversation"><input name="coverage_topic" maxlength="80" placeholder="Optional reviewed coverage topic (never the exact question)"><button>Ask</button></form>
<h2>Active conversation answers</h2>{_answer_history(conversation_id)}
<h2>Review a document</h2><p>Only a verified, classified document hosted at a frozen approved entry may be considered. Use one claim per line as <code>kind|match term|condition|claim text</code>; allowed kinds are {escape(claim_kinds)}, and condition is required only for recommendations. This form records owner-supplied review claims; the app does not independently verify them.</p><form method="post">{token}{conversation}<select name="source">{sources}</select><input name="title" required placeholder="Document title"><input name="date" required placeholder="Document or judgment decision date (YYYY-MM-DD)"><input name="citation" required placeholder="Article / judgment passage citation"><select name="class">{classes}</select><input name="court" placeholder="Court (required for judgments)"><input name="case_reference" placeholder="Case reference or number (required for judgments)"><input name="language" value="fr"><textarea name="topics" required placeholder="Precise legal subject phrases (one per line)"></textarea><textarea name="passage" required placeholder="Exact passage"></textarea><textarea name="claims" required placeholder="supported|precise match phrase||Supported point"></textarea><input name="historical_from" placeholder="Applicable from (YYYY-MM-DD or YYYY)"><input name="historical_to" placeholder="Applicable through (YYYY-MM-DD or YYYY)"><input name="affects_evidence_id" placeholder="Exact affected evidence ID, if this may change a stored source"><label><input type="checkbox" name="is_translation">The passage is a translation</label><input name="translation_of" placeholder="Original passage identifier"><input name="original_language" placeholder="Original language: ar or fr"><textarea name="original_passage" placeholder="Exact retained original passage"></textarea><label><input type="checkbox" name="verified">I reviewed and verified this document (owner declaration)</label><button>Submit to review (not permanent)</button></form>
<h2>Pending review</h2><ul>{candidates}</ul><h2>Potential update notifications</h2><ul>{notices}</ul></html>'''


def _parse_claims(raw, citation):
    claims = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|", 3)]
        if len(parts) != 4:
            raise ValueError("Each claim needs kind|match term|condition|claim text")
        kind, match_term, condition, text = parts
        rule = CLAIM_KINDS.get(kind)
        if rule is None:
            raise ValueError(f"Unknown claim kind: {kind}")
        supporting = (citation,) if rule.citation_required else ()
        claims.append(Claim(text, kind, (match_term,), supporting, condition))
    return tuple(claims)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond(page())

    def do_POST(self):
        form = parse_qs(
            self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(),
            keep_blank_values=True,
        )
        value = lambda key: form.get(key, [""])[0]
        if not compare_digest(value("csrf_token"), CSRF_TOKEN):
            self.respond(page("Invalid request token."), 403)
            return
        conversation_id = value("conversation") or "local"
        try:
            if value("question"):
                APP.ask(value("question"), conversation_id, value("coverage_topic"))
                self.respond(page("Answer recorded in this active conversation.", conversation_id))
                return
            if value("approve"):
                APP.approve_candidate(value("approve"))
                message = "Document approved into the permanent local collection."
            elif value("title"):
                if value("verified") != "on":
                    raise ValueError("Owner review checkbox is required.")
                is_translation = value("is_translation") == "on"
                citation = value("citation")
                APP.submit_candidate(Evidence(
                    source_url=value("source"),
                    title=value("title"),
                    source_date=value("date"),
                    passage=value("passage"),
                    citation=citation,
                    evidence_class=value("class"),
                    verified=True,
                    language=value("language"),
                    original=not is_translation,
                    topics=tuple(line.strip() for line in value("topics").splitlines() if line.strip()),
                    claims=_parse_claims(value("claims"), citation),
                    is_translation=is_translation,
                    translation_of=value("translation_of"),
                    original_language=value("original_language"),
                    original_passage=value("original_passage"),
                    historical_from=value("historical_from"),
                    historical_to=value("historical_to"),
                    affects_evidence_id=value("affects_evidence_id"),
                    court=value("court"),
                    case_reference=value("case_reference"),
                ), conversation_id)
                message = "Candidate recorded for review only; it is not yet in the collection."
            else:
                message = "No action taken."
            self.respond(page(message, conversation_id))
        except Exception as error:
            self.respond(page(str(error), conversation_id), 400)

    def respond(self, html, status=200):
        data = html.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main():
    server = HTTPServer(("127.0.0.1", int(os.getenv("PORT", "8000"))), Handler)
    print("Private local app: http://127.0.0.1:8000 (bound to loopback only)")
    server.serve_forever()


if __name__ == "__main__":
    main()
