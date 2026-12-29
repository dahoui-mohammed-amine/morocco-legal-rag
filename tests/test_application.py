import http.client
from http.server import HTTPServer
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from src.application import Application, Claim, Evidence


SGG = "https://www.sgg.gov.ma/"

FROZEN_CATALOG = (
    ("https://www.sgg.gov.ma/", "statute"),
    ("https://adala.justice.gov.ma/", "statute"),
    ("https://bdj.mmsp.gov.ma/Front/fr/Accueil.aspx", "statute"),
    ("https://www.chambredesrepresentants.ma/", "bill"),
    ("https://www.chambredesconseillers.ma/", "bill"),
    ("https://www.finances.gov.ma/", "statute"),
    ("https://www.data.gov.ma/", "dataset"),
    ("https://www.bkam.ma/", "statute"),
    ("https://www.ammc.ma/", "administrative-record"),
    ("https://www.cndp.ma/", "administrative-record"),
    ("https://portailjugements.justice.gov.ma/Home/", "judgment"),
    ("https://juriscassation.cspj.ma/", "judgment"),
    ("https://www.mahakim.ma/", "case-tracking"),
    ("https://www.cspj.ma/", "administrative-record"),
    ("https://www.courconstitutionnelle.ma/", "judgment"),
    ("https://www.courdescomptes.ma/", "judgment"),
    ("https://www.greffe.courdecassation.ma/", "case-tracking"),
    ("https://www.presidence-du-ministere-public.ma/", "dataset"),
    ("https://marjii.justice.gov.ma/", "directory"),
    ("https://www.ompic.ma/", "business-record"),
    ("https://www.directinfo.ma/", "business-record"),
    ("https://www.ancfcc.gov.ma/", "business-record"),
    ("https://guides.loc.gov/law-morocco", "research-guide"),
)


def synthetic_evidence(
    *,
    source_url=SGG,
    evidence_class="statute",
    title="Synthetic evidence",
    citation="Synthetic article 1",
    topic="synthetic topic",
    match_term="synthetic topic",
    claims=None,
    **changes,
):
    if claims is None:
        claims = (
            Claim(
                text="SYNTHETIC EXAMPLE — no rule of law is stated.",
                kind="supported",
                match_terms=(match_term,),
                supporting_citations=(citation,),
            ),
        )
    values = {
        "source_url": source_url,
        "title": title,
        "source_date": "2024-05-01",
        "passage": "SYNTHETIC EXAMPLE — no rule of law is stated.",
        "citation": citation,
        "evidence_class": evidence_class,
        "verified": True,
        "language": "fr",
        "original": True,
        "topics": (topic,),
        "claims": claims,
        "court": "Synthetic court" if evidence_class == "judgment" else "",
        "case_reference": "Synthetic case 1" if evidence_class == "judgment" else "",
    }
    values.update(changes)
    return Evidence(**values)


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.app = Application(Path(self.temp.name) / "store.json", live_provider=None)

    def tearDown(self):
        self.temp.cleanup()

    def approve(self, evidence):
        candidate = self.app.submit_candidate(evidence)
        return self.app.approve_candidate(candidate.evidence_id)

    def test_question_abstains_without_recording_exact_question(self):
        question = "Quelle est la règle pour le litige nominatif de Mme Exemple ?"
        result = self.app.ask(question, conversation_id="a")
        self.assertEqual(result.status, "abstained")
        self.assertIn("Aucune source", result.answer)
        self.assertEqual(result.citations, ())
        self.assertEqual(self.app.coverage_requests(), ())

        with self.assertRaises(ValueError):
            self.app.ask(
                question,
                conversation_id="a",
                coverage_topic=f"  {question.upper()}  ",
            )
        for equivalent in (
            "Quelle est la règle pour le litige nominatif de Mme Exemple?",
            "Quelle est la règle pour le litige nominatif de Mme Exemple ?",
        ):
            with self.subTest(equivalent=equivalent), self.assertRaises(ValueError):
                self.app.ask(question, conversation_id="a", coverage_topic=equivalent)
        apostrophe_question = "Quelle règle s’applique à Mme Exemple ?"
        with self.assertRaises(ValueError):
            self.app.ask(
                apostrophe_question,
                conversation_id="a",
                coverage_topic="Quelle règle s'applique à Mme Exemple?",
            )
        with self.assertRaises(ValueError):
            self.app.ask(
                "Quelle règle pour Mme Élodie ?",
                conversation_id="a",
                coverage_topic="Quelle regle pour Mme Elodie?",
            )
        self.assertEqual(self.app.coverage_requests(), ())

        self.app.ask(question, conversation_id="a", coverage_topic="litige commercial")
        self.assertEqual(self.app.coverage_requests(), ("litige commercial",))
        self.assertNotIn(question, self.app.coverage_requests())

    def test_all_frozen_catalog_entries_are_manageable_and_other_sources_are_rejected(self):
        candidate_ids = []
        for index, (source_url, evidence_class) in enumerate(FROZEN_CATALOG):
            candidate = self.app.submit_candidate(synthetic_evidence(
                source_url=source_url,
                evidence_class=evidence_class,
                citation=f"Synthetic citation {index}",
            ))
            candidate_ids.append(candidate.evidence_id)
        for candidate_id in candidate_ids:
            self.app.approve_candidate(candidate_id)
        self.assertEqual(len(self.app.collection()), 23)

        for source_url in ("https://www.jurisprudence.ma/", "https://unlisted.invalid/"):
            with self.assertRaises(ValueError):
                self.app.submit_candidate(synthetic_evidence(source_url=source_url))
        self.assertEqual(len(self.app.collection()), 23)

    def test_source_compatible_classification_is_enforced(self):
        for source_url, wrong_class in (
            ("https://www.data.gov.ma/", "statute"),
            ("https://portailjugements.justice.gov.ma/Home/", "statute"),
            ("https://marjii.justice.gov.ma/", "judgment"),
            ("https://guides.loc.gov/law-morocco", "statute"),
        ):
            with self.subTest(source_url=source_url):
                with self.assertRaises(ValueError):
                    self.app.submit_candidate(synthetic_evidence(
                        source_url=source_url,
                        evidence_class=wrong_class,
                    ))

    def test_translation_requires_and_renders_retained_original_passage(self):
        invalid = synthetic_evidence(
            language="fr",
            original=False,
            is_translation=True,
            translation_of="",
        )
        with self.assertRaises(ValueError):
            self.app.submit_candidate(invalid)
        with self.assertRaises(ValueError):
            self.app.submit_candidate(synthetic_evidence(
                original=False,
                is_translation=False,
            ))

        translated = synthetic_evidence(
            language="fr",
            original=False,
            is_translation=True,
            translation_of="Synthetic Arabic passage 1",
            original_language="ar",
            original_passage="نص تركيبي لا يقرر قاعدة قانونية.",
        )
        self.approve(translated)
        answer = self.app.ask("Question about synthetic topic", "a")
        self.assertIn("Passage original (ar)", answer.answer)
        self.assertIn("نص تركيبي", answer.answer)
        self.assertIn("Traduction (fr)", answer.answer)

    def test_claim_matching_requires_subject_and_preserves_claim_types(self):
        divorce = synthetic_evidence(
            topic="divorce",
            match_term="procédure applicable",
            citation="Synthetic divorce article",
        )
        self.approve(divorce)
        unrelated = self.app.ask("Quelle procédure applicable au licenciement ?", "a")
        self.assertEqual(unrelated.status, "abstained")

        citation = "Synthetic dismissal article"
        claims = (
            Claim("Supported dismissal point", "supported", ("licenciement",), (citation,)),
            Claim("Inference about dismissal", "inference", ("licenciement",), (citation,)),
            Claim("Check the contract", "recommendation", ("licenciement",), (citation,), "si le contrat existe"),
            Claim("Contract date", "missing-fact", ("licenciement",)),
            Claim("Unsupported outcome", "unsupported", ("licenciement",)),
        )
        self.approve(synthetic_evidence(
            citation=citation,
            topic="licenciement",
            match_term="licenciement",
            claims=claims,
        ))
        answer = self.app.ask("Question sur le licenciement", "b")
        self.assertEqual(answer.status, "partial")
        self.assertEqual(
            {result.kind for result in answer.claim_results},
            {"supported", "inference", "recommendation", "missing-fact", "unsupported"},
        )
        self.assertIn("Inférence", answer.answer)
        self.assertIn("Élément non appuyé", answer.answer)
        self.assertIn("Recommandation conditionnelle (si le contrat existe)", answer.answer)

    def test_claim_limitations_are_aggregated_without_an_evidence_cap(self):
        for index in range(5):
            self.approve(synthetic_evidence(
                title=f"Synthetic supported item {index}",
                citation=f"Synthetic supported citation {index}",
                topic="coverage scope",
                match_term="coverage scope",
            ))
        self.approve(synthetic_evidence(
            title="Synthetic unsupported item",
            citation="Synthetic unsupported citation",
            topic="coverage scope",
            claims=(Claim("Unsupported scope", "unsupported", ("coverage scope",)),),
        ))
        self.approve(synthetic_evidence(
            title="Synthetic missing-fact item",
            citation="Synthetic missing-fact citation",
            topic="coverage scope",
            claims=(Claim("Missing scope fact", "missing-fact", ("coverage scope",)),),
        ))

        answer = self.app.ask("Question about coverage scope", "a")
        self.assertEqual(answer.status, "partial")
        self.assertEqual(len(answer.citations), 7)
        self.assertEqual(
            {result.kind for result in answer.claim_results},
            {"supported", "unsupported", "missing-fact"},
        )
        self.assertIn("Unsupported scope", answer.answer)
        self.assertIn("Missing scope fact", answer.answer)

    def test_expired_evidence_cannot_answer_an_ordinary_current_question(self):
        self.approve(synthetic_evidence(
            historical_from="1990-01-01",
            historical_to="1999-12-31",
        ))
        answer = self.app.ask("Question on synthetic topic", "a")
        self.assertEqual(answer.status, "abstained")
        self.assertEqual(answer.citations, ())

    def test_document_year_is_not_mistaken_for_historical_legal_intent(self):
        self.approve(synthetic_evidence(
            source_url="https://www.cspj.ma/",
            evidence_class="administrative-record",
            topic="rapport",
            match_term="rapport",
        ))
        answer = self.app.ask("Que prévoit le rapport 2024 ?", "a")
        self.assertEqual(answer.status, "supported")

    def test_historical_intent_does_not_turn_a_report_year_into_an_applicability_period(self):
        self.approve(synthetic_evidence(
            source_url="https://www.cspj.ma/",
            evidence_class="administrative-record",
            topic="règle rapport",
            match_term="règle rapport",
            historical_from="2024-01-01",
            historical_to="2024-12-31",
        ))
        for question in (
            "Quelle était l’ancienne règle citée dans le rapport 2024 ?",
            "Quelle était l’ancienne règle citée dans le rapport publié en 2024 ?",
        ):
            with self.subTest(question=question):
                answer = self.app.ask(question, "a")
                self.assertEqual(answer.status, "abstained")
                self.assertEqual(answer.citations, ())

    def test_undated_historical_tense_abstains_without_substituting_current_evidence(self):
        self.approve(synthetic_evidence(topic="règle", match_term="règle"))
        answer = self.app.ask("Quelle était la règle applicable ?", "a")
        self.assertEqual(answer.status, "abstained")
        self.assertEqual(answer.citations, ())

    def test_historical_language_is_bounded_to_the_legal_request_clause(self):
        self.approve(synthetic_evidence(topic="règle", match_term="règle"))
        answer = self.app.ask(
            "Le rapport était incomplet en 2024; quelle règle s'applique aujourd'hui ?",
            "a",
        )
        self.assertEqual(answer.status, "supported")

    def test_undated_french_and_arabic_historical_requests_abstain(self):
        self.approve(synthetic_evidence(
            topic="règle",
            match_term="règle",
        ))
        self.approve(synthetic_evidence(
            citation="Synthetic Arabic article",
            language="ar",
            topic="القاعدة",
            match_term="القاعدة",
        ))
        french = self.app.ask("Quelle était l'ancienne règle ?", "fr")
        arabic = self.app.ask("ما هي القاعدة القديمة؟", "ar")
        arabic_previous = self.app.ask("ما هي القاعدة السابقة؟", "ar-previous")
        self.assertEqual(french.status, "abstained")
        self.assertEqual(arabic.status, "abstained")
        self.assertEqual(arabic_previous.status, "abstained")
        self.assertIn("historique", french.answer)
        self.assertIn("historique", arabic.answer)

    def test_historical_interval_is_enforced_before_live_fallback(self):
        self.approve(synthetic_evidence(
            citation="Synthetic 2000 version",
            topic="licenciement",
            match_term="licenciement",
            historical_from="2000-01-01",
            historical_to="2005-12-31",
        ))
        historical_live = synthetic_evidence(
            citation="Synthetic 1990 version",
            topic="licenciement",
            match_term="licenciement",
            historical_from="1990-01-01",
            historical_to="1999-12-31",
        )
        self.app.set_live_provider(lambda question: [historical_live])
        answer = self.app.ask("En 1990, quelle règle synthétique de licenciement ?", "a")
        self.assertEqual(answer.status, "supported-live")
        self.assertEqual(answer.citations[0].citation, "Synthetic 1990 version")

    def test_historical_phrasing_is_bounded_in_french_and_arabic(self):
        self.approve(synthetic_evidence(
            citation="Synthetic historical article 5",
            topic="article 5",
            match_term="article 5",
            historical_from="1990-01-01",
            historical_to="1990-12-31",
        ))
        self.approve(synthetic_evidence(
            citation="Synthetic current article 5",
            topic="article 5",
            match_term="article 5",
        ))
        historical = self.app.ask("Que prévoyait l’article 5 en 1990 ?", "fr")
        self.assertEqual(historical.status, "supported")
        self.assertEqual(
            [item.citation for item in historical.citations],
            ["Synthetic historical article 5"],
        )

        self.approve(synthetic_evidence(
            citation="Synthetic workplace article",
            language="ar",
            topic="مكان العمل",
            match_term="مكان العمل",
        ))
        current = self.app.ask("ما هي قاعدة مكان العمل؟", "ar")
        self.assertEqual(current.status, "supported")
        self.assertEqual(current.citations[0].citation, "Synthetic workplace article")

    def test_year_request_requires_and_displays_full_period_coverage(self):
        first = synthetic_evidence(
            citation="Synthetic first-half version",
            topic="règle",
            match_term="règle",
            historical_from="2024-01-01",
            historical_to="2024-06-30",
        )
        second = synthetic_evidence(
            citation="Synthetic second-half version",
            topic="règle",
            match_term="règle",
            historical_from="2024-07-01",
            historical_to="2024-12-31",
        )
        self.approve(first)
        incomplete = self.app.ask("Quelle règle était applicable en 2024 ?", "a")
        self.assertEqual(incomplete.status, "abstained")

        self.approve(second)
        complete = self.app.ask("Quelle règle était applicable en 2024 ?", "a")
        self.assertEqual(complete.status, "supported")
        self.assertEqual(len(complete.citations), 2)
        self.assertIn("Plusieurs versions", complete.answer)

    def test_judgment_requires_and_renders_case_context(self):
        judgment_url = "https://portailjugements.justice.gov.ma/Home/"
        with self.assertRaises(ValueError):
            self.app.submit_candidate(synthetic_evidence(
                source_url=judgment_url,
                evidence_class="judgment",
                court="",
                case_reference="",
            ))

        self.approve(synthetic_evidence(
            source_url=judgment_url,
            evidence_class="judgment",
            court="Synthetic Commercial Court",
            case_reference="Synthetic case 42/2024",
            topic="judgment context",
            match_term="judgment context",
        ))
        answer = self.app.ask("Question on judgment context", "a")
        self.assertEqual(answer.status, "supported")
        self.assertIn("Synthetic Commercial Court", answer.answer)
        self.assertIn("Synthetic case 42/2024", answer.answer)
        self.assertIn("Décision : 2024-05-01", answer.answer)

    def test_approval_uses_stable_candidate_identity_not_citation(self):
        first = self.app.submit_candidate(synthetic_evidence(
            title="First synthetic candidate",
            citation="Duplicated synthetic citation",
        ))
        second = self.app.submit_candidate(synthetic_evidence(
            title="Second synthetic candidate",
            citation="Duplicated synthetic citation",
        ))
        self.assertNotEqual(first.evidence_id, second.evidence_id)
        self.app.approve_candidate(second.evidence_id)
        self.assertEqual(self.app.collection()[0].title, "Second synthetic candidate")
        self.assertEqual(self.app.candidates()[0].evidence_id, first.evidence_id)

        reopened = Application(Path(self.temp.name) / "store.json")
        self.assertEqual(reopened.collection()[0].evidence_id, second.evidence_id)

    def test_update_candidate_must_name_exact_stored_evidence(self):
        with self.assertRaises(ValueError):
            self.app.submit_candidate(synthetic_evidence(
                affects_evidence_id="unknown-stored-id",
            ))

    def test_answer_snapshots_remain_in_their_active_conversation(self):
        stored = self.approve(synthetic_evidence(
            title="Synthetic stored rule",
            citation="Synthetic stored article",
        ))
        update = self.app.submit_candidate(synthetic_evidence(
            source_url="https://www.chambredesrepresentants.ma/",
            evidence_class="bill",
            title="Synthetic possible amendment",
            citation="Synthetic bill passage",
            affects_evidence_id=stored.evidence_id,
        ))
        original_answer = self.app.ask("Question on synthetic topic", "a")
        self.assertEqual(len(original_answer.warnings), 1)

        self.app.approve_candidate(update.evidence_id)
        later_answer = self.app.ask("Question on synthetic topic", "a")
        history = self.app.conversation_answers("a")
        self.assertEqual(history[0], original_answer)
        self.assertEqual(history[0].citations, (stored,))
        self.assertNotEqual(history[0].snapshot_id, later_answer.snapshot_id)
        self.assertEqual(self.app.conversation_answers("b"), ())

        reopened = Application(Path(self.temp.name) / "store.json")
        self.assertEqual(reopened.conversation_answers("a"), ())
        self.assertEqual(len(reopened.collection()), 2)

    def test_later_update_warns_existing_snapshot_without_rewriting_it(self):
        stored = self.approve(synthetic_evidence(
            title="Synthetic original rule",
            citation="Synthetic original article",
        ))
        original = self.app.ask("Question on synthetic topic", " case-a ")
        self.assertEqual(original.warnings, ())

        update = self.app.submit_candidate(synthetic_evidence(
            source_url="https://www.chambredesrepresentants.ma/",
            evidence_class="bill",
            title="Synthetic later bill",
            citation="Synthetic later passage",
            affects_evidence_id=stored.evidence_id,
        ))
        warned = self.app.conversation_answers("case-a")[0]
        self.assertEqual(len(warned.warnings), 1)
        self.assertEqual(warned.answer, original.answer)
        self.assertEqual(warned.citations, original.citations)
        self.assertEqual(warned.snapshot_id, original.snapshot_id)
        self.assertEqual(len(self.app.notifications(" case-a ")), 1)

        self.app.approve_candidate(update.evidence_id)
        approved_warning = self.app.conversation_answers(" case-a ")[0]
        self.assertEqual(approved_warning.warnings, warned.warnings)
        self.assertEqual(approved_warning.answer, original.answer)

    def test_live_passage_lineage_is_stable_only_within_its_conversation(self):
        live = synthetic_evidence(topic="live provision", match_term="live provision")
        self.app.set_live_provider(lambda question: [live])
        first = self.app.ask("Question on live provision", "a")
        repeated = self.app.ask("Question on live provision", "a")
        separate = self.app.ask("Question on live provision", "b")
        lineage = first.citations[0].evidence_id
        self.assertTrue(lineage)
        self.assertEqual(repeated.citations[0].evidence_id, lineage)
        self.assertNotEqual(separate.citations[0].evidence_id, lineage)

        update = synthetic_evidence(
            source_url="https://www.chambredesrepresentants.ma/",
            evidence_class="bill",
            title="Synthetic live provision update",
            citation="Synthetic update passage",
            affects_evidence_id=lineage,
        )
        with self.assertRaises(ValueError):
            self.app.submit_candidate(update, conversation_id="b")
        self.app.submit_candidate(update, conversation_id="a")
        warned = self.app.conversation_answers("a")[0]
        self.assertEqual(len(warned.warnings), 1)
        self.assertEqual(warned.answer, first.answer)
        self.assertEqual(self.app.notifications("b"), ())

    def test_failed_atomic_replace_leaves_memory_and_store_unchanged(self):
        original = self.app.submit_candidate(synthetic_evidence(title="Original candidate"))
        with patch("src.application.os.replace", side_effect=OSError("synthetic disk failure")):
            with self.assertRaises(OSError):
                self.app.submit_candidate(synthetic_evidence(title="Uncommitted candidate"))
            with self.assertRaises(OSError):
                self.app.approve_candidate(original.evidence_id)
        self.assertEqual([item.title for item in self.app.candidates()], ["Original candidate"])
        self.assertEqual(self.app.collection(), ())
        reopened = Application(Path(self.temp.name) / "store.json")
        self.assertEqual([item.title for item in reopened.candidates()], ["Original candidate"])
        self.assertEqual(reopened.collection(), ())

    def test_unverified_and_incompatible_live_evidence_are_ignored(self):
        foreign = synthetic_evidence(source_url="https://example.invalid/")
        string_false = synthetic_evidence(verified="false")
        integer_true = synthetic_evidence(verified=1)
        self.app.set_live_provider(lambda question: [foreign, string_false, integer_true])
        self.assertEqual(self.app.ask("Question on synthetic topic", "a").status, "abstained")

    def test_nonboolean_origin_flags_and_string_match_metadata_are_rejected(self):
        false_original = synthetic_evidence(original="false", is_translation=False)
        string_metadata = synthetic_evidence(
            topic="droit",
            topics="droit",
            claims=(Claim(
                "Unrelated synthetic claim",
                "supported",
                "droit",
                ("Synthetic article 1",),
            ),),
        )
        self.app.set_live_provider(lambda question: [false_original, string_metadata])
        answer = self.app.ask("Quelle règle d’entreprise ?", "a")
        self.assertEqual(answer.status, "abstained")
        self.assertEqual(answer.citations, ())

    def test_empty_live_identity_does_not_link_unrelated_update_warnings(self):
        self.approve(synthetic_evidence(
            source_url="https://www.cspj.ma/",
            evidence_class="administrative-record",
            topic="unrelated record",
            match_term="unrelated record",
        ))
        live = synthetic_evidence(topic="live topic", match_term="live topic")
        self.app.set_live_provider(lambda question: [live])
        answer = self.app.ask("Question on live topic", "a")
        self.assertEqual(answer.status, "supported-live")
        self.assertEqual(answer.warnings, ())
        self.assertEqual(self.app.notifications("a"), ())

    def test_live_evidence_is_ephemeral(self):
        evidence = synthetic_evidence()
        self.app.set_live_provider(lambda question: [evidence])
        answer = self.app.ask("Question on synthetic topic", "a")
        self.assertEqual(answer.status, "supported-live")
        self.assertTrue(answer.citations)
        self.assertEqual(self.app.collection(), ())


class PrivateStoreIgnoreTests(unittest.TestCase):
    def test_default_private_store_and_atomic_temporary_files_are_git_ignored(self):
        repository = Path(__file__).resolve().parents[1]
        for path in (
            "data/legal-store.json",
            "data/.legal-store.json.synthetic.tmp",
        ):
            with self.subTest(path=path):
                result = subprocess.run(
                    ["git", "check-ignore", "--quiet", "--no-index", path],
                    cwd=repository,
                    check=False,
                )
                self.assertEqual(result.returncode, 0)


class WebMutationTests(unittest.TestCase):
    def setUp(self):
        from src import web

        self.web = web
        self.temp = TemporaryDirectory()
        self.old_app = web.APP
        self.old_token = web.CSRF_TOKEN
        web.APP = Application(Path(self.temp.name) / "web-store.json")
        web.CSRF_TOKEN = "synthetic-csrf-token"
        self.server = HTTPServer(("127.0.0.1", 0), web.Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.web.APP = self.old_app
        self.web.CSRF_TOKEN = self.old_token
        self.temp.cleanup()

    def post(self, values):
        connection = http.client.HTTPConnection(*self.server.server_address)
        body = urlencode(values)
        connection.request(
            "POST",
            "/",
            body=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response = connection.getresponse()
        content = response.read().decode()
        connection.close()
        return response.status, content

    def test_every_post_action_requires_the_request_token(self):
        for values in (
            {"question": "Private synthetic question", "coverage_topic": "private topic"},
            {"title": "Fabricated candidate", "verified": "on"},
            {"approve": "fabricated-id"},
        ):
            with self.subTest(values=values):
                status, _ = self.post(values)
                self.assertEqual(status, 403)
        self.assertEqual(self.web.APP.coverage_requests(), ())
        self.assertEqual(self.web.APP.candidates(), ())
        self.assertEqual(self.web.APP.conversation_answers("local"), ())

        status, body = self.post({
            "csrf_token": "synthetic-csrf-token",
            "question": "Private synthetic question",
            "conversation": " case-a ",
        })
        self.assertEqual(status, 200)
        self.assertIn("Answer recorded in this active conversation", body)
        self.assertIn("abstained — snapshot", body)
        self.assertNotIn("No answers in this active conversation", body)
        self.assertEqual(len(self.web.APP.conversation_answers("case-a")), 1)


if __name__ == "__main__":
    unittest.main()
