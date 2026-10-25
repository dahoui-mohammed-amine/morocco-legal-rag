"""Small local legal-evidence application. Evidence text is supplied/reviewed by its owner."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from types import MappingProxyType
import unicodedata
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


@dataclass(frozen=True)
class TemporalRequest:
    historical: bool
    start: date | None = None
    end: date | None = None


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
            if evidence.verified is not True:
                return False
            if not all((evidence.title.strip(), evidence.passage.strip(),
                        evidence.citation.strip(), evidence.source_date.strip())):
                return False
            cls._parse_date(evidence.source_date)
            if evidence.language not in {"ar", "fr"}:
                return False
            if type(evidence.original) is not bool or type(evidence.is_translation) is not bool:
                return False
            if evidence.original == evidence.is_translation:
                return False
            if not cls._text_tuple(evidence.topics):
                return False
            if not isinstance(evidence.claims, tuple) or not evidence.claims:
                return False
            if any(not cls._valid_claim(evidence, claim) for claim in evidence.claims):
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
        if not Application._text_tuple(claim.match_terms):
            return False
        if not isinstance(claim.supporting_citations, tuple) or any(
            not isinstance(citation, str) for citation in claim.supporting_citations
        ):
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
    def _text_tuple(value):
        return (
            isinstance(value, tuple)
            and bool(value)
            and all(isinstance(item, str) and Application._words(item) for item in value)
        )

    @staticmethod
    def _decoded_sequence(value):
        if not isinstance(value, (list, tuple)):
            raise TypeError("Expected a sequence")
        return tuple(value)

    @staticmethod
    def _decode_claim(raw):
        return Claim(
            text=raw["text"],
            kind=raw["kind"],
            match_terms=Application._decoded_sequence(raw["match_terms"]),
            supporting_citations=Application._decoded_sequence(raw.get("supporting_citations", ())),
            condition=raw.get("condition", ""),
        )

    @classmethod
    def _decode(cls, raw):
        values = dict(raw)
        values["topics"] = cls._decoded_sequence(values["topics"])
        values["claims"] = tuple(
            cls._decode_claim(claim) for claim in cls._decoded_sequence(values["claims"])
        )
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

    def submit_candidate(self, evidence, conversation_id="default"):
        candidate = replace(evidence, evidence_id=uuid4().hex)
        if not self._valid(candidate):
            raise ValueError("Candidate is outside the frozen inventory or has invalid evidence metadata")
        known_targets = {item.evidence_id for item in self.collection()}
        known_targets.update(self._conversation_citation_ids(conversation_id))
        if candidate.affects_evidence_id and candidate.affects_evidence_id not in known_targets:
            raise ValueError("Potential updates must identify an exact stored or active-conversation passage")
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

    def _record_coverage_request(self, topic, question):
        topic = " ".join(topic.split())
        if not topic:
            return
        if len(topic) > 80:
            raise ValueError("Coverage topic must be 80 characters or fewer")
        if self._normalized_text(topic) == self._normalized_text(question):
            raise ValueError("Coverage topic must not repeat the exact question")
        if topic not in self._data["coverage"]:
            data = deepcopy(self._data)
            data["coverage"].append(topic)
            self._commit(data)

    def coverage_requests(self):
        return tuple(self._data["coverage"])

    @staticmethod
    def _conversation_id(conversation_id):
        return conversation_id.strip() or "default"

    def _conversation(self, conversation_id):
        identity = self._conversation_id(conversation_id)
        return self._conversations.setdefault(identity, {"answers": [], "lineages": {}})

    def _conversation_citation_ids(self, conversation_id):
        conversation = self._conversations.get(self._conversation_id(conversation_id))
        if not conversation:
            return set()
        return {
            citation.evidence_id
            for answer in conversation["answers"]
            for citation in answer.citations
            if citation.evidence_id
        }

    def _local_live_evidence(self, evidence, conversation_id):
        conversation = self._conversation(conversation_id)
        signature = (
            evidence.source_url,
            evidence.evidence_class,
            evidence.citation,
            evidence.historical_from,
            evidence.historical_to,
            evidence.case_reference,
        )
        lineage = conversation["lineages"].setdefault(signature, f"local-{uuid4().hex}")
        return replace(evidence, evidence_id=lineage)

    def conversation_answers(self, conversation_id):
        conversation = self._conversations.get(self._conversation_id(conversation_id))
        if not conversation:
            return ()
        return tuple(
            replace(
                answer,
                warnings=tuple(dict.fromkeys((*answer.warnings, *self._warnings_for(answer.citations)))),
            )
            for answer in conversation["answers"]
        )

    def notifications(self, conversation_id="default"):
        return tuple(dict.fromkeys(
            warning
            for answer in self.conversation_answers(conversation_id)
            for warning in answer.warnings
        ))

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
        temporal = self._historical_request(question)
        stored = tuple(item for item in self.collection() if self._valid(item))
        matches = self._matching_evidence(question, stored, temporal)
        path = "stored snapshot"
        used_live = False
        if not self._can_answer(matches, temporal):
            has_stored_limits = bool(matches)
            live = tuple(item for item in self._live(question) if self._valid(item))
            live_matches = tuple(
                (self._local_live_evidence(item, conversation_id), claims)
                for item, claims in self._matching_evidence(question, live, temporal)
            )
            matches += live_matches
            if live_matches and self._can_answer(matches, temporal):
                used_live = True
                path = (
                    "stored limitations plus live evidence for this request (live evidence not stored)"
                    if has_stored_limits else
                    "live evidence for this request (not stored)"
                )
        if not self._can_answer(matches, temporal):
            if coverage_topic.strip():
                self._record_coverage_request(coverage_topic, question)
            text = (
                "La version historique applicable ne peut pas être établie à partir des sources disponibles; aucune règle actuelle n'est substituée."
                if temporal.historical else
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
        warnings = self._warnings_for(evidence)

        snapshot_id = uuid4().hex
        arabic = bool(re.search(r"[\u0600-\u06ff]", question))
        lines = [
            (f"الخلاصة محدودة بالمقاطع المحددة ({path})." if arabic else
             f"Conclusion limitée aux passages identifiés ({path})."),
            f"Snapshot: {snapshot_id}",
        ]
        intervals = {
            (item.historical_from, item.historical_to)
            for item, claims in selected
            if item.historical_from
            and any(CLAIM_KINDS[claim.kind].answerable for claim in claims)
        }
        if temporal.historical and temporal.start != temporal.end and len(intervals) > 1:
            lines.append("Plusieurs versions couvrent la période demandée; elles sont présentées séparément.")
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
            lines.append(f"Identifiant de passage : {item.evidence_id}.")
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
            warnings,
            snapshot_id,
            claim_results,
        )
        self._conversation(conversation_id)["answers"].append(answer)
        return answer

    @classmethod
    def _matching_evidence(cls, question, evidence_items, temporal):
        matches = []
        for evidence in evidence_items:
            if not cls._temporally_eligible(evidence, temporal):
                continue
            claims = cls._matching_claims(question, evidence)
            if claims:
                matches.append((evidence, claims))
        return matches

    @classmethod
    def _can_answer(cls, matches, temporal):
        if not cls._has_answerable_claim(matches):
            return False
        if not temporal.historical:
            return True
        return cls._historical_coverage_established(matches, temporal)

    @staticmethod
    def _has_answerable_claim(matches):
        return any(
            CLAIM_KINDS[claim.kind].answerable
            for _, claims in matches
            for claim in claims
        )

    @classmethod
    def _historical_coverage_established(cls, matches, temporal):
        if temporal.start is None or temporal.end is None:
            return False
        intervals = []
        for evidence, claims in matches:
            if not any(CLAIM_KINDS[claim.kind].answerable for claim in claims):
                continue
            start = max(temporal.start, cls._parse_date(evidence.historical_from))
            end = min(temporal.end, cls._parse_date(evidence.historical_to, end_of_year=True))
            intervals.append((start, end))
        cursor = temporal.start
        for start, end in sorted(intervals):
            if start > cursor:
                return False
            if end >= cursor:
                cursor = end + timedelta(days=1)
            if cursor > temporal.end:
                return True
        return False

    def _warnings_for(self, citations):
        cited_ids = {item.evidence_id for item in citations if item.evidence_id}
        warnings = []
        for update in (*self.candidates(), *self.collection()):
            if (
                self._valid(update)
                and update.affects_evidence_id
                and update.affects_evidence_id in cited_ids
                and update.evidence_id not in cited_ids
            ):
                warnings.append(
                    f"Élément potentiellement pertinent (non intégré): {update.title}, "
                    f"{update.source_date}, {update.evidence_class}. La réponse conserve le snapshot."
                )
        return tuple(dict.fromkeys(warnings))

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
        return set(re.findall(r"\w+", text.lower()))

    @staticmethod
    def _normalized_text(text):
        normalized = unicodedata.normalize("NFKD", text.casefold())
        normalized = "".join(character for character in normalized if not unicodedata.combining(character))
        return " ".join(re.findall(r"\w+", normalized))

    @staticmethod
    def _applicability_token(normalized, legal_terms_fr, legal_terms_ar):
        date_token = r"(?:19|20)\d{2}(?:-\d{2}-\d{2})?"
        clause = r"[^;.!?؟\n]"
        direct_patterns = (
            rf"\b(?:applicable|en vigueur)\s+(?:en|au)\s+(?P<date>{date_token})\b",
            rf"(?:ساري|نافذ|مطبق)\w*\s+(?:في|سنة|عام)\s*(?P<date>{date_token})\b",
        )
        for pattern in direct_patterns:
            match = re.search(pattern, normalized)
            if match:
                return match.group("date")
        for match in re.finditer(
            rf"\b(?:en|au)\s+(?P<date>{date_token})\b(?P<context>{clause}{{0,80}}?)"
            rf"\b(?:{legal_terms_fr})\b",
            normalized,
        ):
            surrounding = normalized[max(0, match.start() - 80):match.start()] + match.group("context")
            if not re.search(r"\b(?:rapport|document|édition|publication)\b", surrounding):
                return match.group("date")
        for match in re.finditer(
            rf"\b(?:{legal_terms_fr})\b(?P<context>{clause}{{0,80}}?)"
            rf"\b(?:en|au)\s+(?P<date>{date_token})\b",
            normalized,
        ):
            if not re.search(r"\b(?:rapport|document|édition|publication)\b", match.group("context")):
                return match.group("date")
        for match in re.finditer(
            rf"(?:في|سنة|عام)\s*(?P<date>{date_token})\b(?P<context>{clause}{{0,80}}?)"
            rf"(?:{legal_terms_ar})",
            normalized,
        ):
            surrounding = normalized[max(0, match.start() - 80):match.start()] + match.group("context")
            if not re.search(r"(?:تقرير|وثيقة|نشرة|منشور)", surrounding):
                return match.group("date")
        for match in re.finditer(
            rf"(?:{legal_terms_ar})(?P<context>{clause}{{0,80}}?)(?:في|سنة|عام)\s*"
            rf"(?P<date>{date_token})\b",
            normalized,
        ):
            if not re.search(r"(?:تقرير|وثيقة|نشرة|منشور)", match.group("context")):
                return match.group("date")
        return None

    @classmethod
    def _historical_request(cls, question):
        normalized = question.lower().translate(str.maketrans(
            "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
            "01234567890123456789",
        ))
        legal_terms_fr = r"article|règle|droit|loi|texte|version|procédure|disposition|jugement|arrêt"
        legal_terms_ar = r"المادة|القانون|القاعدة|النص|النسخة|الإجراء|الحكم|القرار"
        legal_clauses = tuple(
            clause
            for clause in re.split(r"[;.!?؟\n]+", normalized)
            if re.search(rf"\b(?:{legal_terms_fr})\b|(?:{legal_terms_ar})", clause)
        )
        intent = legal_clauses[-1] if legal_clauses else normalized
        applicability_token = cls._applicability_token(intent, legal_terms_fr, legal_terms_ar)
        historical_cue = bool(re.search(
            r"\b(?:historique|anciens?|anciennes?|autrefois|auparavant|précédemment)\b"
            r"|à l['’]époque|en vigueur (?:en|au)|applicable (?:en|au)"
            r"|\b(?:ال)?(?:تاريخي|تاريخية|قديم|قديمة|سابق|سابقة)\b"
            r"|\b(?:سابقا|سابقاً|آنذاك)\b|في ذلك الوقت",
            intent,
        ))
        legal_past = bool(re.search(
            rf"\b(?:prévoyait|prévoyaient|était|étaient)\b[^;.!?؟\n]{{0,80}}\b(?:{legal_terms_fr})\b"
            rf"|\b(?:{legal_terms_fr})\b[^;.!?؟\n]{{0,80}}\b(?:prévoyait|prévoyaient|était|étaient)\b"
            rf"|\b(?:كان|كانت)\b[^;.!?؟\n]{{0,80}}\b(?:{legal_terms_ar})\b"
            rf"|\b(?:{legal_terms_ar})\b[^;.!?؟\n]{{0,80}}\b(?:كان|كانت)\b",
            intent,
        ))
        if not historical_cue and not legal_past and applicability_token is None:
            return TemporalRequest(False)
        if applicability_token and len(applicability_token) > 4:
            requested = cls._parse_date(applicability_token)
            return TemporalRequest(True, requested, requested)
        if applicability_token:
            requested_year = int(applicability_token)
            return TemporalRequest(True, date(requested_year, 1, 1), date(requested_year, 12, 31))
        return TemporalRequest(True)

    @classmethod
    def _temporally_eligible(cls, evidence, temporal):
        if temporal.historical:
            if temporal.start is None or temporal.end is None:
                return False
            if not evidence.historical_from or not evidence.historical_to:
                return False
            start = cls._parse_date(evidence.historical_from)
            end = cls._parse_date(evidence.historical_to, end_of_year=True)
            return start <= temporal.end and end >= temporal.start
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
