import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.application import Application, Evidence


SGG = "https://www.sgg.gov.ma/"


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.app = Application(Path(self.temp.name) / "store.json", live_provider=None)

    def tearDown(self):
        self.temp.cleanup()

    def test_question_is_abstained_when_no_provider_or_collection_is_configured(self):
        result = self.app.ask("Quelle est la règle applicable ?", conversation_id="a")
        self.assertEqual(result.status, "abstained")
        self.assertIn("Aucune source", result.answer)
        self.assertEqual(result.citations, ())

    def test_verified_eligible_approved_material_answers_with_precise_citation_and_date(self):
        self.app.submit_candidate(Evidence(
            source_url=SGG, title="Synthèse synthétique — non juridique", source_date="2024-05-01",
            passage="EXEMPLE SYNTHÉTIQUE : aucune règle de droit n'est énoncée.", citation="Article fictif 1",
            evidence_class="statute", verified=True, language="fr", original=True,
            claims=("EXEMPLE SYNTHÉTIQUE",),
        ))
        self.app.approve_candidate("Article fictif 1")
        result = self.app.ask("EXEMPLE SYNTHÉTIQUE", conversation_id="a")
        self.assertEqual(result.status, "supported")
        self.assertIn("EXEMPLE SYNTHÉTIQUE", result.answer)
        self.assertEqual(result.citations[0].citation, "Article fictif 1")
        self.assertIn("2024-05-01", result.answer)

    def test_excluded_source_and_unverified_material_never_enter_collection(self):
        for url, verified in [("https://www.jurisprudence.ma/", True), ("https://www.sgg.gov.ma/", False)]:
            with self.assertRaises(ValueError):
                self.app.submit_candidate(Evidence(
                    source_url=url, title="Synthetic", source_date="2024-01-01", passage="synthetic",
                    citation="Article X", evidence_class="statute", verified=verified, language="fr",
                    original=True, claims=("claim",),
                ))
        self.assertEqual(self.app.collection(), ())

    def test_frozen_inventory_has_only_the_23_approved_catalog_entries(self):
        from src.application import OFFICIAL_SOURCES
        self.assertEqual(len(OFFICIAL_SOURCES), 23)
        self.assertNotIn("https://www.jurisprudence.ma/", OFFICIAL_SOURCES)
        self.assertIn("https://guides.loc.gov/law-morocco", OFFICIAL_SOURCES)

    def test_coverage_request_does_not_authorize_a_source(self):
        self.app.record_coverage_request("environnement")
        self.assertEqual(self.app.coverage_requests(), ("environnement",))
        self.assertEqual(self.app.collection(), ())

    def test_conversation_context_is_isolated_and_unknown_historical_version_abstains(self):
        self.app.remember_fact("a", "lieu", "Rabat")
        self.assertEqual(self.app.conversation_facts("a"), {"lieu": "Rabat"})
        self.assertEqual(self.app.conversation_facts("b"), {})
        result = self.app.ask("Quelle était la règle en 1990 ?", conversation_id="b")
        self.assertEqual(result.status, "abstained")
        self.assertIn("historique", result.answer.lower())

    def test_candidate_persistence_requires_separate_manual_approval(self):
        evidence = Evidence(
            source_url=SGG, title="Synthetic candidate", source_date="2024-05-01", passage="EXEMPLE SYNTHÉTIQUE",
            citation="Article fictif 3", evidence_class="statute", verified=True, language="fr", original=True,
            claims=("EXEMPLE SYNTHÉTIQUE",),
        )
        self.app.submit_candidate(evidence)
        reopened = Application(Path(self.temp.name) / "store.json", live_provider=None)
        self.assertEqual(len(reopened.candidates()), 1)
        self.assertEqual(reopened.collection(), ())
        reopened.approve_candidate("Article fictif 3")
        self.assertEqual(len(Application(reopened.path).collection()), 1)

    def test_relevant_update_warning_does_not_change_stored_answer(self):
        stored = Evidence(SGG, "Synthetic stored rule", "2020-01-01", "EXEMPLE SYNTHÉTIQUE", "Article fictif 4", "statute", True, "fr", True, ("EXEMPLE SYNTHÉTIQUE",))
        update = Evidence(SGG, "Synthetic possible amendment", "2024-01-01", "EXEMPLE SYNTHÉTIQUE", "Article fictif 5", "bill", True, "fr", True, ("EXEMPLE SYNTHÉTIQUE",), affects_citation="Article fictif 4")
        self.app.submit_candidate(stored); self.app.approve_candidate("Article fictif 4")
        self.app.submit_candidate(update)
        result = self.app.ask("EXEMPLE SYNTHÉTIQUE", "a")
        self.assertEqual(result.citations[0].citation, "Article fictif 4")
        self.assertEqual(len(result.warnings), 1)
        self.assertEqual(len(self.app.notifications()), 1)

    def test_unrelated_live_evidence_is_ignored_and_bad_live_source_abstains(self):
        foreign = Evidence("https://example.invalid/", "Synthetic", "2024-01-01", "EXEMPLE SYNTHÉTIQUE", "Article X", "statute", True, "fr", True, ("EXEMPLE SYNTHÉTIQUE",))
        self.app.set_live_provider(lambda question: [foreign])
        self.assertEqual(self.app.ask("EXEMPLE SYNTHÉTIQUE", "a").status, "abstained")

    def test_manual_approval_is_required_and_live_evidence_is_ephemeral(self):
        evidence = Evidence(
            source_url=SGG, title="Synthetic live item", source_date="2024-05-01", passage="EXEMPLE SYNTHÉTIQUE",
            citation="Article fictif 2", evidence_class="statute", verified=True, language="fr", original=True,
            claims=("EXEMPLE SYNTHÉTIQUE",),
        )
        self.app.set_live_provider(lambda question: [evidence])
        result = self.app.ask("Question EXEMPLE SYNTHÉTIQUE", conversation_id="a")
        self.assertEqual(result.status, "supported-live")
        self.assertTrue(result.citations)
        self.assertEqual(self.app.collection(), ())
        self.assertEqual(len(self.app.notifications()), 0)


if __name__ == "__main__":
    unittest.main()
