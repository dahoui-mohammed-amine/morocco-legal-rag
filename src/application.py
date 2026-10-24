"""Small local legal-evidence application. Evidence text is supplied/reviewed by its owner."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import date
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from types import MappingProxyType
from urllib.request import Request, urlopen
from uuid import uuid4


EVIDENCE_CLASSES = (
    "statute",
    "judgment",
    "bill",
    "dataset",
    "directory",
    "administrative-record",
    "business-record",
    "case-tracking",
    "research-guide",
)

SOURCE_CLASSIFICATIONS = MappingProxyType({
    "https://www.sgg.gov.ma/": frozenset({"statute"}),
    "https://adala.justice.gov.ma/": frozenset({"statute", "administrative-record"}),
    "https://bdj.mmsp.gov.ma/Front/fr/Accueil.aspx": frozenset({"statute", "administrative-record"}),
    "https://www.chambredesrepresentants.ma/": frozenset({"bill", "administrative-record"}),
    "https://www.chambredesconseillers.ma/": frozenset({"bill", "administrative-record"}),
    "https://www.finances.gov.ma/": frozenset({"statute", "administrative-record"}),
    "https://www.data.gov.ma/": frozenset({"dataset", "administrative-record"}),
    "https://www.bkam.ma/": frozenset({"statute", "administrative-record"}),
    "https://www.ammc.ma/": frozenset({"statute", "administrative-record"}),
    "https://www.cndp.ma/": frozenset({"statute", "administrative-record"}),
    "https://portailjugements.justice.gov.ma/Home/": frozenset({"judgment"}),
    "https://juriscassation.cspj.ma/": frozenset({"judgment"}),
    "https://www.mahakim.ma/": frozenset({"case-tracking"}),
    "https://www.cspj.ma/": frozenset({"administrative-record"}),
    "https://www.courconstitutionnelle.ma/": frozenset({"judgment"}),
    "https://www.courdescomptes.ma/": frozenset({"judgment", "administrative-record"}),
    "https://www.greffe.courdecassation.ma/": frozenset({"case-tracking"}),
    "https://www.presidence-du-ministere-public.ma/": frozenset({"administrative-record", "dataset"}),
    "https://marjii.justice.gov.ma/": frozenset({"directory"}),
    "https://www.ompic.ma/": frozenset({"business-record"}),
    "https://www.directinfo.ma/": frozenset({"business-record"}),
    "https://www.ancfcc.gov.ma/": frozenset({"business-record"}),
    "https://guides.loc.gov/law-morocco": frozenset({"research-guide"}),
})

OFFICIAL_SOURCES = frozenset(SOURCE_CLASSIFICATIONS)


@dataclass(frozen=True)
class ClaimKind:
    citation_required: bool
    answerable: bool
    condition_required: bool
    fully_supported: bool
    label: str


CLAIM_KINDS = MappingProxyType({
    "supported": ClaimKind(True, True, False, True, "Élément appuyé"),
    "inference": ClaimKind(True, True, False, False, "Inférence"),
    "recommendation": ClaimKind(True, True, True, False, "Recommandation conditionnelle"),
    "missing-fact": ClaimKind(False, False, False, False, "Fait manquant"),
    "unsupported": ClaimKind(False, False, False, False, "Élément non appuyé"),
})


@dataclass(frozen=True)
class Claim:
    text: str
    kind: str
    match_terms: tuple[str, ...]
    supporting_citations: tuple[str, ...] = ()
    condition: str = ""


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
    topics: tuple[str, ...]
    claims: tuple[Claim, ...]
    evidence_id: str = ""
    declared_currentness: str = ""
    is_translation: bool = False
    translation_of: str = ""
    original_passage: str = ""
    original_language: str = ""
    historical_from: str = ""
    historical_to: str = ""
    affects_evidence_id: str = ""
    court: str = ""
    case_reference: str = ""


@dataclass(frozen=True)
class ClaimResult:
    text: str
    kind: str
    supporting_citations: tuple[str, ...]
    evidence_id: str
    condition: str = ""


@dataclass(frozen=True)
class Answer:
    status: str
    answer: str
    citations: tuple[Evidence, ...]
    warnings: tuple[str, ...] = ()
    snapshot_id: str = ""
    claim_results: tuple[ClaimResult, ...] = ()


class Application:
    def __init__(self, store_path: Path, live_provider=None):
        self.path = Path(store_path)
        self.live_provider = live_provider
        self._data = {"candidates": [], "collection": [], "coverage": []}
        self._conversations = {}
        if self.path.exists():
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            for key in self._data:
                value = loaded.get(key, [])
                if not isinstance(value, list):
                    raise ValueError(f"Invalid persisted {key} data")
                self._data[key] = value

    def set_live_provider(self, provider):
        self.live_provider = provider

    @classmethod
    def _valid(cls, evidence):
        try:
            allowed_classes = SOURCE_CLASSIFICATIONS[evidence.source_url]
            if evidence.evidence_class not in allowed_classes:
                return False
            if evidence.evidence_class not in EVIDENCE_CLASSES:
                return False
            if not all((evidence.verified, evidence.title.strip(), evidence.passage.strip(),
                        evidence.citation.strip(), evidence.source_date.strip())):
                return False
            cls._parse_date(evidence.source_date)
            if evidence.language not in {"ar", "fr"}:
                return False
            if not evidence.topics or any(not cls._words(topic) for topic in evidence.topics):
                return False
            if not evidence.claims or any(not cls._valid_claim(evidence, claim) for claim in evidence.claims):
                return False
            if bool(evidence.historical_from) != bool(evidence.historical_to):
                return False
            if evidence.historical_from:
                start = cls._parse_date(evidence.historical_from)
                end = cls._parse_date(evidence.historical_to, end_of_year=True)
                if start > end:
                    return False
            if evidence.evidence_class == "judgment":
                if not evidence.court.strip() or not evidence.case_reference.strip():
                    return False
            elif evidence.court or evidence.case_reference:
                return False
            if evidence.is_translation:
                if evidence.original or not evidence.translation_of.strip() or not evidence.original_passage.strip():
                    return False
                if evidence.original_language not in {"ar", "fr"} or evidence.original_language == evidence.language:
                    return False
            elif not evidence.original or evidence.translation_of or evidence.original_passage or evidence.original_language:
                return False
            return True
        except (AttributeError, KeyError, TypeError, ValueError):
            return False

    @staticmethod
    def _valid_claim(evidence, claim):
        rule = CLAIM_KINDS.get(claim.kind)
        if rule is None or not claim.text.strip():
            return False
        if not claim.match_terms or any(not Application._words(term) for term in claim.match_terms):
            return False
        if rule.citation_required:
            if claim.supporting_citations != (evidence.citation,):
                return False
        elif claim.supporting_citations:
            return False
        if rule.condition_required and not claim.condition.strip():
            return False
        if not rule.condition_required and claim.condition:
            return False
        return True

    @staticmethod
    def _decode_claim(raw):
        return Claim(
            text=raw["text"],
            kind=raw["kind"],
            match_terms=tuple(raw["match_terms"]),
            supporting_citations=tuple(raw.get("supporting_citations", ())),
            condition=raw.get("condition", ""),
        )

    @classmethod
    def _decode(cls, raw):
        values = dict(raw)
        values["topics"] = tuple(values["topics"])
        values["claims"] = tuple(cls._decode_claim(claim) for claim in values["claims"])
        return Evidence(**values)

    @staticmethod
    def _encode(evidence):
        return asdict(evidence)

    def _persist(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self.path)
        except Exception:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise

    def _commit(self, data):
        self._persist(data)
        self._data = data

    def submit_candidate(self, evidence):
        candidate = replace(evidence, evidence_id=uuid4().hex)
        if not self._valid(candidate):
            raise ValueError("Candidate is outside the frozen inventory or has invalid evidence metadata")
        if candidate.affects_evidence_id and candidate.affects_evidence_id not in {
            item.evidence_id for item in self.collection()
        }:
            raise ValueError("Potential updates must identify an exact stored evidence item")
        data = deepcopy(self._data)
        data["candidates"].append(self._encode(candidate))
        self._commit(data)
        return candidate

    def candidates(self):
        return tuple(self._decode(item) for item in self._data["candidates"])

    def approve_candidate(self, evidence_id):
        data = deepcopy(self._data)
        found_index = next(
            (index for index, item in enumerate(data["candidates"]) if item["evidence_id"] == evidence_id),
            None,
        )
        if found_index is None:
            raise ValueError("No reviewed candidate has that identity")
        found = data["candidates"].pop(found_index)
        if not self._valid(self._decode(found)):
            raise ValueError("Candidate no longer satisfies evidence requirements")
        data["collection"].append(found)
        self._commit(data)
        return self._decode(found)

    def collection(self):
        return tuple(self._decode(item) for item in self._data["collection"])

    def record_coverage_request(self, topic):
        topic = " ".join(topic.split())
        if not topic:
            return
        if len(topic) > 80:
            raise ValueError("Coverage topic must be 80 characters or fewer")
        if topic not in self._data["coverage"]:
            data = deepcopy(self._data)
            data["coverage"].append(topic)
            self._commit(data)

    def coverage_requests(self):
        return tuple(self._data["coverage"])

    def _conversation(self, conversation_id):
        conversation_id = conversation_id.strip() or "default"
        return self._conversations.setdefault(conversation_id, {"facts": {}, "answers": []})

    def remember_fact(self, conversation_id, name, value):
        self._conversation(conversation_id)["facts"][name] = value

    def conversation_facts(self, conversation_id):
        conversation = self._conversations.get(conversation_id)
        return dict(conversation["facts"]) if conversation else {}

    def conversation_answers(self, conversation_id):
        conversation = self._conversations.get(conversation_id)
        return tuple(conversation["answers"]) if conversation else ()

    def notifications(self, conversation_id="default"):
        return tuple(
            warning
            for answer in self.conversation_answers(conversation_id)
            for warning in answer.warnings
        )

    def _live(self, question):
        if self.live_provider is not None:
            try:
                return list(self.live_provider(question))
            except Exception:
                return []
        endpoint = os.getenv("LEGAL_RETRIEVAL_ENDPOINT", "").strip()
        if not endpoint:
            return []
        try:
            request = Request(
                endpoint,
                data=json.dumps({"question": question}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=12) as response:
                body = json.loads(response.read())
            return [self._decode(item) for item in body.get("evidence", [])]
        except Exception:
            return []

    def ask(self, question, conversation_id="default", coverage_topic=""):
        question = question.strip()
        if not question:
            raise ValueError("Question is required")
        historical, requested_date = self._historical_request(question)
        stored = tuple(item for item in self.collection() if self._valid(item))
        matches = self._matching_evidence(question, stored, historical, requested_date)
        path = "stored snapshot"
        used_live = False
        if not self._has_answerable_claim(matches):
            has_stored_limits = bool(matches)
            live = tuple(item for item in self._live(question) if self._valid(item))
            live_matches = self._matching_evidence(question, live, historical, requested_date)
            if self._has_answerable_claim(live_matches):
                matches += live_matches
                used_live = True
                path = (
                    "stored limitations plus live evidence for this request (live evidence not stored)"
                    if has_stored_limits else
                    "live evidence for this request (not stored)"
                )
        if not self._has_answerable_claim(matches):
            if coverage_topic.strip():
                self.record_coverage_request(coverage_topic)
            text = (
                "La version historique applicable ne peut pas être établie à partir des sources disponibles; aucune règle actuelle n'est substituée."
                if historical else
                "Aucune source vérifiée ne permet de soutenir une réponse. La couverture est insuffisante; aucune règle de droit n'est inventée."
            )
            answer = Answer("abstained", text, (), snapshot_id=uuid4().hex)
            self._conversation(conversation_id)["answers"].append(answer)
            return answer

        selected = matches
        evidence = tuple(item for item, _ in selected)
        claim_results = tuple(
            ClaimResult(
                text=claim.text,
                kind=claim.kind,
                supporting_citations=claim.supporting_citations,
                evidence_id=item.evidence_id,
                condition=claim.condition,
            )
            for item, claims in selected
            for claim in claims
        )
        warnings = []
        selected_ids = {item.evidence_id for item in evidence}
        for candidate in self.candidates():
            if candidate.affects_evidence_id in selected_ids:
                warnings.append(
                    f"Élément potentiellement pertinent (non intégré): {candidate.title}, "
                    f"{candidate.source_date}, {candidate.evidence_class}. La réponse conserve le snapshot."
                )

        snapshot_id = uuid4().hex
        arabic = bool(re.search(r"[\u0600-\u06ff]", question))
        lines = [
            (f"الخلاصة محدودة بالمقاطع المحددة ({path})." if arabic else
             f"Conclusion limitée aux passages identifiés ({path})."),
            f"Snapshot: {snapshot_id}",
        ]
        kind_labels = {
            "statute": "texte législatif",
            "judgment": "raisonnement judiciaire (contexte propre à l'affaire)",
            "bill": "projet de loi",
            "research-guide": "guide de recherche, non-source primaire marocaine",
        }
        for item, claims in selected:
            kind = kind_labels.get(item.evidence_class, item.evidence_class)
            lines.append(
                f"{kind} — {item.citation} — {item.title}, {item.source_date}. "
                f"Currentness: {item.declared_currentness or 'non déclarée'} "
                "(déclarée par le propriétaire, non vérifiée)."
            )
            if item.evidence_class == "judgment":
                lines.append(
                    f"Juridiction : {item.court} — Affaire : {item.case_reference} — "
                    f"Décision : {item.source_date}."
                )
            if item.is_translation:
                lines.append(f"Passage original ({item.original_language}) — {item.translation_of} : {item.original_passage}")
                lines.append(f"Traduction ({item.language}) : {item.passage}")
            else:
                prefix = "النص الأصلي: " if arabic else "Passage original : "
                lines.append(prefix + item.passage)
            for claim in claims:
                rule = CLAIM_KINDS[claim.kind]
                if rule.condition_required:
                    lines.append(f"{rule.label} ({claim.condition}) : {claim.text}")
                else:
                    lines.append(f"{rule.label} : {claim.text}")
        lines.append(
            "يجب التحقق من الوقائع الناقصة والنطاق والصلاحية الحالية؛ لا توجد نتيجة مضمونة."
            if arabic else
            "Les faits manquants, la portée et la validité actuelle doivent être vérifiés; aucune issue n'est garantie."
        )
        partial = any(not CLAIM_KINDS[result.kind].fully_supported for result in claim_results)
        status = "partial" if partial else "supported"
        if used_live:
            status += "-live"
        answer = Answer(
            status,
            "\n".join(lines),
            evidence,
            tuple(warnings),
            snapshot_id,
            claim_results,
        )
        self._conversation(conversation_id)["answers"].append(answer)
        return answer

    @classmethod
    def _matching_evidence(cls, question, evidence_items, historical, requested_date):
        matches = []
        for evidence in evidence_items:
            if not cls._temporally_eligible(evidence, historical, requested_date):
                continue
            claims = cls._matching_claims(question, evidence)
            if claims:
                matches.append((evidence, claims))
        return matches

    @staticmethod
    def _has_answerable_claim(matches):
        return any(
            CLAIM_KINDS[claim.kind].answerable
            for _, claims in matches
            for claim in claims
        )

    @classmethod
    def _matching_claims(cls, question, evidence):
        question_words = cls._words(question)
        topic_match = any(cls._words(topic) <= question_words for topic in evidence.topics)
        if not topic_match:
            return ()
        return tuple(
            claim
            for claim in evidence.claims
            if any(cls._words(term) <= question_words for term in claim.match_terms)
        )

    @staticmethod
    def _words(text):
        return {word for word in re.findall(r"[\w\u0600-\u06ff]+", text.lower()) if word}

    @classmethod
    def _historical_request(cls, question):
        normalized = question.lower().translate(str.maketrans(
            "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
            "01234567890123456789",
        ))
        historical_cue = bool(re.search(
            r"\b(?:historique|anciens?|anciennes?|autrefois|auparavant|précédemment|était|étaient)\b"
            r"|à l['’]époque|en vigueur (?:en|au)|applicable (?:en|au)"
            r"|تاريخي|تاريخية|قديم|قديمة|سابقا|سابقاً|آنذاك|في ذلك الوقت|كان|كانت",
            normalized,
        ))
        legal_period = bool(re.search(
            r"\b(?:règle|droit|loi|texte|version|procédure|disposition)\b.{0,80}"
            r"\b(?:en|au)\s+(?:19|20)\d{2}"
            r"|\b(?:en|au)\s+(?:19|20)\d{2}.{0,80}"
            r"\b(?:règle|droit|loi|texte|version|procédure|disposition)\b"
            r"|(?:القانون|القاعدة|النص|النسخة|الإجراء).{0,80}(?:سنة|عام|في)\s*(?:19|20)\d{2}",
            normalized,
        ))
        if not historical_cue and not legal_period:
            return False, None
        full_date = re.search(r"\b((?:19|20)\d{2}-\d{2}-\d{2})\b", normalized)
        if full_date:
            return True, cls._parse_date(full_date.group(1))
        year = re.search(r"\b((?:19|20)\d{2})\b", normalized)
        return True, cls._parse_date(year.group(1)) if year else None

    @classmethod
    def _temporally_eligible(cls, evidence, historical, requested_date):
        if historical:
            return requested_date is not None and cls._applies_on(evidence, requested_date)
        if evidence.historical_from:
            return cls._applies_on(evidence, date.today())
        return True

    @classmethod
    def _applies_on(cls, evidence, requested_date):
        if not evidence.historical_from or not evidence.historical_to:
            return False
        start = cls._parse_date(evidence.historical_from)
        end = cls._parse_date(evidence.historical_to, end_of_year=True)
        return start <= requested_date <= end

    @staticmethod
    def _parse_date(value, end_of_year=False):
        if re.fullmatch(r"\d{4}", value):
            return date(int(value), 12 if end_of_year else 1, 31 if end_of_year else 1)
        return date.fromisoformat(value)
