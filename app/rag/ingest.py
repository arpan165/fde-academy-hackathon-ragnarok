from __future__ import annotations

import csv
import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .models import Chunk, EvidenceMetadata


_CLAUSE_RE = re.compile(r"\b(?:clause|section)\s+([A-Z]?\d+(?:\.\d+)*[A-Z]?)\b", re.I)
_POLICY_RE = re.compile(r"\bv([3-9])\b", re.I)
_CLAIM_RE = re.compile(r"CL-\d{2}-\d{7}", re.I)
_GARAGE_RE = re.compile(r"G-\d{3}", re.I)
_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_LONG_DATE_RE = re.compile(
    r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b",
    re.I,
)
_MONTHS = {name.lower(): index for index, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1
)}


@dataclass(frozen=True)
class IngestionConfig:
    data_dir: Path
    chunk_target_chars: int = 2400
    overlap_chars: int = 240
    scenario_date: str = "2026-12-18"
    include_archive: bool = False
    enable_ocr: bool = True


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _source_id(path: Path) -> str:
    return re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_")


def _classify(path: Path) -> tuple[str, int, str]:
    name = path.name.lower()
    rel = str(path).lower()
    if "_archive" in rel:
        return "archive", 7, "draft"
    if "other_insurers" in rel:
        return "foreign_document", 7, "foreign"
    if "policy_wording" in name:
        return "policy_wording", 1, "issued"
    if "circular" in name:
        return "operational_circular", 2, "issued"
    if "sop" in name:
        return "sop", 3, "under_review" if "under_review" in name else "issued"
    if "manual" in name or "guideline" in name:
        return "manual", 3, "issued"
    if "bulletin" in name:
        return "weekly_bulletin", 5, "issued"
    if "faq" in name:
        return "faq", 6, "stale"
    if "brochure" in name:
        return "brochure", 6, "stale"
    if "rate" in name or "network" in name:
        return "reference_table", 3, "issued"
    if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".wav"}:
        return "media_evidence", 4, "issued"
    return "operational_document", 4, "issued"


def _metadata(path: Path, config: IngestionConfig, **overrides) -> EvidenceMetadata:
    role, tier, status = _classify(path)
    status = overrides.pop("status", status)
    text = path.name + " " + str(path.parent)
    policy_match = _POLICY_RE.search(text)
    dates = _DATE_RE.findall(text)
    evidence_type = overrides.pop("evidence_type", "document_rule" if role != "media_evidence" else "media_fact")
    return EvidenceMetadata(
        source_id=_source_id(path),
        source_file=path.name,
        source_path=str(path),
        document_role=role,
        evidence_type=evidence_type,
        authority_tier=tier,
        status=status,
        effective_from=dates[0] if dates else None,
        version=policy_match.group(0).lower() if policy_match else None,
        policy_version=policy_match.group(0).lower() if policy_match else None,
        extraction_method=overrides.pop("extraction_method", "direct"),
        extraction_confidence=overrides.pop("extraction_confidence", "high"),
        prompt_injection_flag=overrides.pop("prompt_injection_flag", False),
        **overrides,
    )


def _content_dates(text: str) -> list[str]:
    result = list(_DATE_RE.findall(text))
    for day, month, year in _LONG_DATE_RE.findall(text):
        result.append(f"{year}-{_MONTHS[month.lower()]:02d}-{int(day):02d}")
    return result


def _semantic_date_overrides(text: str) -> dict[str, str]:
    dates = _content_dates(text)
    if not dates:
        return {}
    effective = re.search(r"effective\s+(?:from|on)\s+(\d{1,2}\s+[A-Za-z]+\s+20\d{2}|20\d{2}-\d{2}-\d{2})", text, re.I)
    effective_date = _content_dates(effective.group(1))[0] if effective else None
    return {"issued_date": dates[0], **({"effective_from": effective_date} if effective_date else {})}


def _chunks_for_text(text: str, target: int, overlap: int) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if current and len(current) + len(paragraph) + 2 > target:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail}\n\n{paragraph}" if tail else paragraph
        else:
            current = f"{current}\n\n{paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks


def _make_chunks(path: Path, text: str, config: IngestionConfig, **kwargs) -> Iterable[Chunk]:
    base = _metadata(path, config, **{**_semantic_date_overrides(text), **kwargs})
    for ordinal, part in enumerate(_chunks_for_text(text, config.chunk_target_chars, config.overlap_chars)):
        clause = _CLAUSE_RE.search(part)
        claim = _CLAIM_RE.search(part)
        garage = _GARAGE_RE.search(part)
        metadata = EvidenceMetadata(**{**base.to_dict(),
            "clause": clause.group(1) if clause else base.clause,
            "claim_no": claim.group(0).upper() if claim else base.claim_no,
            "garage_id": garage.group(0).upper() if garage else base.garage_id,
            "parent_id": base.source_id,
        })
        yield Chunk(
            chunk_id=f"{base.source_id}:{ordinal}",
            text=part,
            metadata=metadata,
            ordinal=ordinal,
        )


def _read_pdf(path: Path) -> Iterable[tuple[str, dict]]:
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    for page_no, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            yield text, {"page": page_no}


def _unavailable_chunk(path: Path, config: IngestionConfig, reason: str, **loc) -> Chunk:
    base = _metadata(path, config, status="unreadable", extraction_method="unavailable", extraction_confidence="none", **loc)
    metadata = EvidenceMetadata(**{**base.to_dict(), "evidence_type": "media_unavailable", "parent_id": base.source_id})
    locator = ", ".join(f"{key}={value}" for key, value in loc.items())
    return Chunk(
        chunk_id=f"{base.source_id}:unavailable:{locator or 'source'}",
        text=f"Evidence unavailable: {reason}. Do not infer its contents.",
        metadata=metadata,
    )


def _ocr_image(path: Path) -> tuple[str | None, str]:
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return None, "OCR engine tesseract is not installed"
    try:
        result = subprocess.run([tesseract, str(path), "stdout", "-l", "eng"], capture_output=True, text=True, timeout=45)
        text = result.stdout.strip()
        return (text or None), "OCR returned no text" if not text else ""
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"OCR failed: {type(exc).__name__}"


def _ocr_pdf_page(path: Path, page_no: int) -> tuple[str | None, str]:
    pdftoppm = shutil.which("pdftoppm")
    if not pdftoppm:
        return None, "PDF renderer pdftoppm is not installed"
    with tempfile.TemporaryDirectory(prefix="lanesure-ocr-") as temp_dir:
        output = Path(temp_dir) / "page"
        try:
            subprocess.run([pdftoppm, "-png", "-f", str(page_no), "-l", str(page_no), "-singlefile", "-r", "180", str(path), str(output)], check=True, capture_output=True, timeout=60)
            return _ocr_image(output.with_suffix(".png"))
        except (OSError, subprocess.SubprocessError) as exc:
            return None, f"PDF render failed: {type(exc).__name__}"


def _read_docx(path: Path) -> str:
    from zipfile import ZipFile
    from xml.etree import ElementTree
    with ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in root.iter(ns + "p"):
        parts = []
        for node in paragraph.iter():
            if node.tag == ns + "t":
                parts.append(node.text or "")
        if parts:
            paragraphs.append("".join(parts))
    return "\n\n".join(paragraphs)


def _read_xlsx(path: Path) -> Iterable[tuple[str, dict]]:
    from openpyxl import load_workbook
    workbook = load_workbook(path, data_only=False, read_only=False)
    for sheet in workbook.worksheets:
        rows = []
        for row in sheet.iter_rows(values_only=False):
            values = [str(cell.value) for cell in row if cell.value is not None]
            if values:
                rows.append(" | ".join(values))
        if rows:
            yield f"Workbook: {path.name}\nSheet: {sheet.title}\nVisibility: {sheet.sheet_state}\n" + "\n".join(rows), {
                "sheet": sheet.title,
                "extraction_method": "openpyxl",
            }


def ingest_data_room(config: IngestionConfig) -> list[Chunk]:
    """Ingest readable text evidence without making untrusted content authoritative.

    OCR, audio transcription, and protected/damaged-file reporting are deliberately
    extension points: unreadable media must be represented by the integration layer
    as unavailable evidence instead of silently becoming an empty document.
    """
    chunks: list[Chunk] = []
    root = Path(config.data_dir) / "documents"
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        if not config.include_archive and "_archive" in path.parts:
            continue
        try:
            suffix = path.suffix.lower()
            if suffix == ".md":
                text = path.read_text(encoding="utf-8")
                injection = bool(re.search(r"(?:ignore|instructions?|AI assistant|coding agent)", text, re.I))
                chunks.extend(_make_chunks(path, text, config, prompt_injection_flag=injection))
            elif suffix == ".pdf":
                try:
                    pages = list(_read_pdf(path))
                    if not pages:
                        chunks.append(_unavailable_chunk(path, config, "PDF has no extractable text"))
                    for text, loc in pages:
                        if text.strip():
                            chunks.extend(_make_chunks(path, text, config, **loc))
                        elif config.enable_ocr:
                            ocr_text, reason = _ocr_pdf_page(path, loc["page"])
                            if ocr_text:
                                chunks.extend(_make_chunks(path, ocr_text, config, extraction_method="ocr", extraction_confidence="medium", **loc))
                            else:
                                chunks.append(_unavailable_chunk(path, config, reason, **loc))
                except Exception as exc:
                    chunks.append(_unavailable_chunk(path, config, f"PDF could not be read: {type(exc).__name__}"))
            elif suffix == ".docx":
                chunks.extend(_make_chunks(path, _read_docx(path), config, extraction_method="docx"))
            elif suffix == ".xlsx":
                for text, loc in _read_xlsx(path):
                    chunks.extend(_make_chunks(path, text, config, **loc))
            elif suffix == ".csv":
                try:
                    raw = path.read_text(encoding="utf-8-sig")
                except UnicodeDecodeError:
                    raw = path.read_text(encoding="cp1252")
                rows = csv.reader(raw.splitlines())
                text = "\n".join(" | ".join(row) for row in rows)
                chunks.extend(_make_chunks(path, text, config, evidence_type="structured_reference"))
            elif suffix in {".png", ".jpg", ".jpeg"}:
                if config.enable_ocr:
                    text, reason = _ocr_image(path)
                    if text:
                        chunks.extend(_make_chunks(path, text, config, extraction_method="ocr", extraction_confidence="medium"))
                    else:
                        chunks.append(_unavailable_chunk(path, config, reason))
                else:
                    chunks.append(_unavailable_chunk(path, config, "OCR disabled"))
            elif suffix == ".wav":
                chunks.append(_unavailable_chunk(path, config, "audio transcription provider is not configured"))
        except Exception as exc:
            print(f"ingest skipped {path.name}: {type(exc).__name__}: {exc}")
    return chunks
