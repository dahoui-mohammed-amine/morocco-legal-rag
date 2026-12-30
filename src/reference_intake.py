"""Stage metadata for one local institutional PDF without publishing evidence."""
from __future__ import annotations

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from uuid import uuid4

from .application import SOURCE_CLASSIFICATIONS


REVIEW_QUEUE = Path("data/processed/reference-review")
MANIFEST_FIELDS = (
    "source_url", "document_url", "title", "publication_date", "document_id",
    "permission_status", "permission_basis",
)


def _manifest(path: Path) -> dict[str, str]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("manifest must be a JSON object")
    manifest = {}
    for field in MANIFEST_FIELDS:
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty text")
        manifest[field] = value.strip()
    if raw.keys() != manifest.keys():
        raise ValueError("manifest contains unknown fields")

    source = manifest["source_url"]
    classes = SOURCE_CLASSIFICATIONS.get(source)
    if not classes or classes == {"research-guide"}:
        raise ValueError("source_url must match a Moroccan institutional entry in the frozen catalog")

    document = manifest["document_url"]
    try:
        location = urlsplit(document)
        valid_location = (
            location.scheme == "https" and location.netloc.lower() == urlsplit(source).netloc
            and location.path not in {"", "/"} and not location.fragment
            and not any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in document)
        )
    except ValueError:
        valid_location = False
    if not valid_location:
        raise ValueError("document_url must be an HTTPS document locator on the catalog host")

    published = manifest["publication_date"]
    try:
        if date.fromisoformat(published).isoformat() != published:
            raise ValueError
    except ValueError:
        raise ValueError("publication_date must be a valid YYYY-MM-DD date") from None
    if manifest["permission_status"] != "confirmed":
        raise ValueError("permission_status must be confirmed by the operator before intake")
    return manifest


def _pdf_fingerprint(path: Path) -> str:
    if not path.is_file():
        raise ValueError("PDF must be a local regular file")
    with path.open("rb") as pdf:
        header = pdf.read(8)
        if not re.fullmatch(rb"%PDF-[12]\.[0-9]", header):
            raise ValueError("file does not start with a PDF signature")
        digest = sha256(header)
        for block in iter(lambda: pdf.read(128 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stage_reference(manifest_path: Path, pdf_path: Path) -> Path:
    """Queue declared provenance bound to the supplied bytes; do not copy the PDF."""
    record = {
        "status": "pending_review",
        "manifest": _manifest(manifest_path),
        "pdf_sha256": _pdf_fingerprint(pdf_path),
    }
    REVIEW_QUEUE.mkdir(parents=True, exist_ok=True)
    entry = REVIEW_QUEUE / f"{uuid4().hex}.json"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=REVIEW_QUEUE, delete=False) as temp:
        temporary_path = Path(temp.name)
        try:
            json.dump(record, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
            temp.close()
            temporary_path.replace(entry)
        finally:
            temporary_path.unlink(missing_ok=True)
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="local JSON provenance and permission manifest")
    parser.add_argument("pdf", type=Path, help="local PDF supplied by the operator")
    args = parser.parse_args()
    try:
        print(stage_reference(args.manifest, args.pdf))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
