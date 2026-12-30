import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReferenceIntakeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "sample.pdf"
        # Synthetic signature fixture, not a parseable document or legal evidence.
        self.pdf.write_bytes(b"%PDF-1.7\nsynthetic fixture\n")
        self.manifest = {
            "source_url": "https://www.sgg.gov.ma/",
            "document_url": "https://www.sgg.gov.ma/synthetic/sample.pdf",
            "title": "وثيقة تجريبية",
            "publication_date": "2025-01-15",
            "document_id": "synthetic-1",
            "permission_status": "confirmed",
            "permission_basis": "Synthetic test declaration only",
        }
        self.queue = self.root / "data/processed/reference-review"

    def stage(self, manifest):
        manifest_path = self.root / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-m", "src.reference_intake", str(manifest_path), str(self.pdf)],
            cwd=self.root, env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True, text=True, check=False,
        )

    def test_stages_metadata_and_pdf_fingerprint_outside_the_legal_store(self):
        store = self.root / "data/legal-store.json"
        store.parent.mkdir()
        original_store = '{"candidates": [], "collection": [], "coverage": []}'
        store.write_text(original_store, encoding="utf-8")

        result = self.stage(self.manifest)

        self.assertEqual(result.returncode, 0, result.stderr)
        entry, = self.queue.iterdir()
        self.assertEqual(Path(result.stdout.strip()), entry.relative_to(self.root))
        record = json.loads(entry.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "pending_review")
        self.assertEqual(record["manifest"], self.manifest)
        self.assertEqual(record["pdf_sha256"], "33d4441402124e873df98a527c98ed26fdf5b04fa5bc148fb9671fe6a8adf68d")
        self.assertEqual(store.read_text(encoding="utf-8"), original_store)
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", str(entry.relative_to(self.root))], cwd=ROOT,
        )
        self.assertEqual(ignored.returncode, 0)

    def test_rejects_missing_provenance_or_unconfirmed_permission(self):
        for field, value in (
            ("source_url", "https://example.org/"),
            ("source_url", "https://guides.loc.gov/law-morocco"),
            ("document_url", "https://www.sgg.gov.ma@other.example/sample.pdf"),
            ("document_url", "http://www.sgg.gov.ma/sample.pdf"),
            ("publication_date", "2025-02-30"),
            ("document_id", ""),
            ("permission_status", "unknown"),
            ("permission_basis", "  "),
        ):
            with self.subTest(field=field, value=value):
                result = self.stage({**self.manifest, field: value})
                self.assertEqual(result.returncode, 2)
                self.assertIn(field, result.stderr)
                self.assertFalse(self.queue.exists())
        incomplete = dict(self.manifest)
        del incomplete["publication_date"]
        result = self.stage(incomplete)
        self.assertEqual(result.returncode, 2)
        self.assertIn("publication_date", result.stderr)
        self.assertFalse(self.queue.exists())

    def test_rejects_non_pdf_file_despite_pdf_extension(self):
        self.pdf.write_bytes(b"<html>not a PDF</html>")
        result = self.stage(self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("PDF signature", result.stderr)
        self.assertFalse(self.queue.exists())
