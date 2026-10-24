"""Small local legal-evidence application. Evidence text is supplied/reviewed by its owner."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen

OFFICIAL_SOURCES = {
    "https://www.sgg.gov.ma/", "https://adala.justice.gov.ma/",
    "https://bdj.mmsp.gov.ma/Front/fr/Accueil.aspx", "https://www.chambredesrepresentants.ma/",
    "https://www.chambredesconseillers.ma/", "https://www.finances.gov.ma/",
    "https://www.data.gov.ma/", "https://www.bkam.ma/", "https://www.ammc.ma/",
    "https://www.cndp.ma/", "https://portailjugements.justice.gov.ma/Home/",
    "https://juriscassation.cspj.ma/", "https://www.mahakim.ma/", "https://www.cspj.ma/",
    "https://www.courconstitutionnelle.ma/", "https://www.courdescomptes.ma/",
    "https://www.greffe.courdecassation.ma/", "https://www.presidence-du-ministere-public.ma/",
    "https://marjii.justice.gov.ma/", "https://www.ompic.ma/", "https://www.directinfo.ma/",
    "https://www.ancfcc.gov.ma/", "https://guides.loc.gov/law-morocco",
}

@dataclass(frozen=True)
class Evidence:
    source_url: str
    title: str
    source_date: str
    passage: str
    citation: str
    evidence_class: str
    verified: bool
    language: str
    original: bool
    claims: tuple[str, ...]
    declared_currentness: str = ""
    is_translation: bool = False
    translation_of: str = ""
    historical_from: str = ""
    historical_to: str = ""
    affects_citation: str = ""

@dataclass(frozen=True)
class Answer:
    status: str
    answer: str
    citations: tuple[Evidence, ...]
    warnings: tuple[str, ...] = ()

class Application:
    def __init__(self, store_path: Path, live_provider=None):
        self.path = Path(store_path)
        self.live_provider = live_provider
        self._data = {"candidates": [], "collection": [], "coverage": [], "facts": {}, "notifications": []}
        if self.path.exists():
            self._data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def set_live_provider(self, provider):
        self.live_provider = provider

    @staticmethod
    def _valid(evidence):
        if evidence.source_url not in OFFICIAL_SOURCES:
            return False
        if not evidence.verified or not evidence.title or not evidence.passage or not evidence.citation or not evidence.source_date:
            return False
        if evidence.evidence_class not in {"statute", "judgment", "bill", "dataset", "directory", "administrative-record", "business-record", "case-tracking", "research-guide"}:
            return False
        if evidence.source_url == "https://guides.loc.gov/law-morocco" and evidence.evidence_class != "research-guide":
            return False
        return True

    @staticmethod
    def _decode(raw):
        return Evidence(**{**raw, "claims": tuple(raw.get("claims", ()))})

    @staticmethod
    def _encode(evidence):
        return asdict(evidence)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")

    def submit_candidate(self, evidence):
        if not self._valid(evidence):
            raise ValueError("Candidate is outside the frozen inventory or lacks document verification/classification metadata")
        self._data["candidates"].append(self._encode(evidence)); self._save()

    def candidates(self):
        return tuple(self._decode(item) for item in self._data["candidates"])

    def approve_candidate(self, citation):
        candidates = self._data["candidates"]
        found = next((item for item in candidates if item["citation"] == citation), None)
        if found is None: raise ValueError("No reviewed candidate has that citation")
        self._data["collection"].append(found); candidates.remove(found); self._save()

    def collection(self):
        return tuple(self._decode(item) for item in self._data["collection"])

    def record_coverage_request(self, topic):
        topic = topic.strip()
        if topic and topic not in self._data["coverage"]:
            self._data["coverage"].append(topic); self._save()

    def coverage_requests(self): return tuple(self._data["coverage"])
    def notifications(self): return tuple(self._data["notifications"])

    def remember_fact(self, conversation_id, name, value):
        self._data["facts"].setdefault(conversation_id, {})[name] = value; self._save()

    def conversation_facts(self, conversation_id):
        return dict(self._data["facts"].get(conversation_id, {}))

    def _live(self, question):
        if self.live_provider is not None:
            try: return list(self.live_provider(question))
            except Exception: return []
        endpoint = os.getenv("LEGAL_RETRIEVAL_ENDPOINT", "").strip()
        if not endpoint: return []
        try:
            req = Request(endpoint, data=json.dumps({"question": question}).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urlopen(req, timeout=12) as response:
                body = json.loads(response.read())
            return [self._decode(item) for item in body.get("evidence", [])]
        except Exception: return []

    def ask(self, question, conversation_id="default"):
        historical = bool(re.search(r"\b(19|20)\d{2}\b|historique|ancien|ancienne|ماضي|سنة", question.lower()))
        pool = list(self.collection())
        matching = [e for e in pool if self._matches(question, e)]
        path = "stored snapshot"
        if not matching:
            matching = [e for e in self._live(question) if self._valid(e) and self._matches(question, e)]
            path = "live evidence for this request (not stored)"
        matching = [e for e in matching if not historical or (e.historical_from and e.historical_to)]
        if not matching:
            self.record_coverage_request(question[:180])
            text = ("La version historique applicable ne peut pas être établie à partir des sources disponibles; aucune règle actuelle n'est substituée." if historical else
                    "Aucune source vérifiée ne permet de soutenir une réponse. La couverture est insuffisante; aucune règle de droit n'est inventée.")
            return Answer("abstained", text, ())
        evidence = tuple(matching[:4])
        warnings = []
        for candidate in self.candidates():
            if candidate.affects_citation and any(candidate.affects_citation == item.citation for item in evidence):
                warning = f"Élément potentiellement pertinent (non intégré): {candidate.title}, {candidate.source_date}, {candidate.evidence_class}. La réponse conserve le snapshot."
                warnings.append(warning)
                if warning not in self._data["notifications"]: self._data["notifications"].append(warning)
        self._save()
        arabic = bool(re.search(r"[\u0600-\u06ff]", question))
        lines = [(f"الخلاصة محدودة بالمقاطع المحددة ({path})." if arabic else f"Conclusion limitée aux passages identifiés ({path}).")]
        for item in evidence:
            kind = {"statute": "texte législatif", "judgment": "raisonnement judiciaire (contexte propre à l'affaire)", "bill": "projet de loi", "research-guide": "guide de recherche, non-source primaire marocaine"}.get(item.evidence_class, item.evidence_class)
            lines.append(f"{kind} — {item.citation} — {item.title}, {item.source_date}. Currentness: {item.declared_currentness or 'non déclarée'} (déclarée par le propriétaire, non vérifiée).")
            lines.append((("ترجمة: " if item.is_translation else "النص الأصلي: ") if arabic else ("Traduction : " if item.is_translation else "Passage original : ")) + item.passage)
            for claim in item.claims: lines.append(("عنصر مدعوم: " if arabic else "Élément appuyé : ") + claim)
        lines.append("يجب التحقق من الوقائع الناقصة والنطاق والصلاحية الحالية؛ لا توجد نتيجة مضمونة." if arabic else "Les faits manquants, la portée et la validité actuelle doivent être vérifiés; aucune issue n'est garantie.")
        return Answer("supported-live" if path.startswith("live") else "supported", "\n".join(lines), evidence, tuple(warnings))

    @staticmethod
    def _matches(question, evidence):
        words = lambda text: {w for w in re.findall(r"[\w\u0600-\u06ff]+", text.lower()) if len(w) > 3}
        q = words(question)
        material = words(" ".join(evidence.claims))
        return bool(q and material and len(q & material) >= 2)


def configured_live_provider():
    """Retrieve from a configured retrieval gateway; never generates legal text."""
    return None
