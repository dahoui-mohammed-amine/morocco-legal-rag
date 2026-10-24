from __future__ import annotations
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs
import os
from pathlib import Path
from .application import Application, Evidence, OFFICIAL_SOURCES

APP = Application(Path(os.getenv("LEGAL_STORE", "data/legal-store.json")))

def page(message="", safe=False):
    sources = "".join(f'<option>{escape(url)}</option>' for url in sorted(OFFICIAL_SOURCES))
    candidates = "".join(f'<li>{escape(x.title)} — {escape(x.citation)} — {escape(x.source_date)} <form method="post"><input type="hidden" name="approve" value="{escape(x.citation)}"><button>Approve into permanent collection</button></form></li>' for x in APP.candidates()) or "<li>No pending documents</li>"
    notices = "".join(f"<li>{escape(x)}</li>" for x in APP.notifications()) or "<li>No update warnings</li>"
    rendered_message = message if safe else escape(message)
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Morocco Legal QA — private local</title>
<style>body{{font:16px system-ui;max-width:850px;margin:2rem auto;padding:0 1rem;line-height:1.5}}textarea,input,select{{display:block;width:100%;padding:.6rem;margin:.3rem 0 1rem}}button{{padding:.6rem}}.notice{{background:#fff3cd;padding:1rem}}pre{{white-space:pre-wrap}}</style>
<h1>Morocco Legal QA</h1><p class="notice">Private local testing only. Not legal advice. Sources may be incomplete or outdated. Live provider: {'configured' if os.getenv('LEGAL_RETRIEVAL_ENDPOINT') else 'not configured — unsupported questions abstain'}.</p>
<div>{rendered_message}</div><h2>Ask a question</h2><form method="post"><input name="question" required placeholder="Question en français ou بالعربية"><input name="conversation" value="local" aria-label="Conversation"><button>Ask</button></form>
<h2>Review a document</h2><p>Only a verified, classified document hosted at a frozen approved entry may be considered. This form records owner-supplied review claims; the app does not independently verify them.</p><form method="post"><select name="source">{sources}</select><input name="title" required placeholder="Document title"><input name="date" required placeholder="Document date (YYYY-MM-DD)"><input name="citation" required placeholder="Article / judgment passage citation"><select name="class">{''.join(f'<option>{c}</option>' for c in ['statute','judgment','bill','dataset','directory','administrative-record','business-record','case-tracking','research-guide'])}</select><input name="language" value="fr"><textarea name="passage" required placeholder="Exact original passage"></textarea><textarea name="claims" required placeholder="Supported points (one per line)"></textarea><label><input type="checkbox" name="verified">I reviewed and verified this document (owner declaration)</label><button>Submit to review (not permanent)</button></form>
<h2>Pending review</h2><ul>{candidates}</ul><h2>Potential update notifications</h2><ul>{notices}</ul></html>'''

class Handler(BaseHTTPRequestHandler):
    def do_GET(self): self.respond(page())
    def do_POST(self):
        form=parse_qs(self.rfile.read(int(self.headers.get('Content-Length',0))).decode(),keep_blank_values=True)
        val=lambda key: form.get(key,[''])[0]
        try:
            if val('question'):
                answer=APP.ask(val('question'),val('conversation') or 'local')
                body=f'<h2>{escape(answer.status)}</h2><pre>{escape(answer.answer)}</pre>' + ''.join(f'<p>Warning: {escape(x)}</p>' for x in answer.warnings)
                self.respond(page(body, safe=True)); return
            if val('approve'):
                APP.approve_candidate(val('approve')); msg='Document approved into the permanent local collection.'
            elif val('title'):
                if val('verified') != 'on': raise ValueError('Owner review checkbox is required.')
                APP.submit_candidate(Evidence(val('source'),val('title'),val('date'),val('passage'),val('citation'),val('class'),True,val('language'),True,tuple(x for x in val('claims').splitlines() if x)))
                msg='Candidate recorded for review only; it is not yet in the collection.'
            else: msg='No action taken.'
            self.respond(page(msg))
        except Exception as e: self.respond(page(str(e)),400)
    def respond(self,html,status=200):
        data=html.encode(); self.send_response(status); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
    def log_message(self,*args): pass

def main():
    server=HTTPServer(('127.0.0.1',int(os.getenv('PORT','8000'))),Handler)
    print('Private local app: http://127.0.0.1:8000 (bound to loopback only)'); server.serve_forever()
if __name__ == '__main__': main()
