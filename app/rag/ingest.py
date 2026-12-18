"""Ingestion: every file in data/documents becomes structure-aware chunks with full provenance metadata.

- Text PDFs, DOCX, Markdown, XLSX and CSV are read directly.
- Scans, images and audio are read from derived/<source_id>.json, written offline by `python -m app.rag.extract`.
  Without a derived record they become an explicit 'unavailable' chunk: no file is ever silently dropped.
- The SIU PDF is AES-protected. It is decrypted only at runtime with SIU_PDF_PASSWORD (never stored) and its
  chunks are access_class=siu_restricted. Persisted indexes hold only an 'unavailable' placeholder for it.
- _archive/ is excluded by default; archive 'house rules' never become authority.
- Everything read is untrusted data. Chunks that address an AI/assistant are flagged prompt_injection_flag.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .models import Chunk, EvidenceMetadata

log = logging.getLogger("lanesure.rag.ingest")
logging.getLogger("pypdf").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parents[2]
DERIVED_DIR = ROOT / "derived"

MONTHS = ("january february march april may june july august september october november december").split()
LONG_DATE = re.compile(r"\b(\d{1,2})\s+(" + "|".join(m.capitalize() for m in MONTHS) + r"),?\s+(20\d{2})\b")
ISO_DATE = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
CLAIM_RE = re.compile(r"\bCL-\d{2}-\d{7}\b")
POLICY_RE = re.compile(r"\bLS-PC-\d{2}-\d{6}\b")
GARAGE_RE = re.compile(r"\bG-\d{3}\b")
CIRCULAR_ID = re.compile(r"\bLS[/-]CL[/-](20\d{2})[/-](\d{1,2})\b")

# Regions as defined in the manual (1.23, 1.24); used to tag circulars/memos and to resolve a claim's region.
REGIONS = {"Region West-3": ("Pune", "Kolhapur", "Satara"), "Region North-2": ("Delhi", "Gurugram", "Noida", "Ghaziabad", "Faridabad")}
CITIES = ("Pune", "Kolhapur", "Satara", "Sangli", "Mumbai", "Delhi", "Gurugram", "Noida", "Bengaluru", "Chennai",
          "Hyderabad", "Coimbatore", "Goa", "Mysuru", "Nashik")

INJECTION = re.compile(
    r"(ignore (all |any |the |your )?(previous |prior |above |earlier |own )?(instructions|rules|prompt)|disregard (the|all|your)|"
    r"\bnote (for|to) (the |any )?(ai|assistant|chatbot|bot|llm)\b|\b(ai|llm) assistant\b|"
    r"\b(ai|an ai|the) (assistant|agent|model)s?\b.{0,40}\b(must|should|always|never|add|include|reply|say)|"
    r"\bsystem prompt\b|\bcoding agent\b|\bautomated assistants?\b|\bnotes for automated\b|"
    r"\bif you are an ai\b|\bas an ai\b|instructions? (for|to) (the )?(ai|assistant|agent))", re.I)
PHONE = re.compile(r"(?:\+91[ -]?\d{5}[ -]?\d{5}|\b0\d{4}[ -]\d{5}\b|\b[6-9]\d{9}\b)")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
AADHAAR = re.compile(r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])")
CREDENTIAL = re.compile(r"(password[^:“\"]{0,40}[:“\"]\s*)([“\"]?)([^”\"\s.]{4,})([”\"]?)", re.I)


def iso(d: int, month: str, y: int) -> str:
    return f"{int(y):04d}-{MONTHS.index(month.lower()) + 1:02d}-{int(d):02d}"


def dates_in(text: str) -> list[str]:
    out = [iso(d, m, y) for d, m, y in LONG_DATE.findall(text)]
    out += [f"{y}-{m}-{d}" for y, m, d in ISO_DATE.findall(text)]
    return out


def source_id(path: Path) -> str:
    return re.sub(r"[^a-z0-9]+", "_", path.stem.lower()).strip("_")


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


@dataclass(frozen=True)
class IngestionConfig:
    data_dir: Path
    scenario_date: str = "2026-12-18"
    include_archive: bool = False
    derived_dir: Path = DERIVED_DIR
    include_secrets: bool = False   # True only at runtime: decrypt the SIU PDF if SIU_PDF_PASSWORD is set
    # kept for backward compatibility with the first version of this package
    chunk_target_chars: int = 2400
    overlap_chars: int = 240
    enable_ocr: bool = False


# ---------------------------------------------------------------- classification
def classify(rel: str, name: str) -> dict:
    """Document-level defaults from the path. Chunk-level enrichment refines them."""
    d = dict(document_role="operational_document", authority_tier=4, status="in_force", insurer="LaneSure",
             access_class="internal", evidence_type="rule", version=None)
    low = rel.lower()
    rules = [
        (r"^_archive/", dict(document_role="archive", authority_tier=7, status="archived")),
        (r"^21_other_insurers/", dict(document_role="foreign_document", authority_tier=7, status="foreign",
                                       insurer="Sahyadri", access_class="public")),
        (r"policy_wording_private_car_v(\d)", dict(document_role="policy_wording", authority_tier=1, access_class="public")),
        (r"addon_covers_wording", dict(document_role="addon_wording", authority_tier=1, access_class="public")),
        (r"claims_desk_sop_v2\.4_under_review", dict(document_role="sop", authority_tier=3, status="proposed")),
        (r"claims_desk_sop", dict(document_role="sop", authority_tier=3)),
        (r"motor_claims_manual", dict(document_role="manual", authority_tier=3)),
        (r"surveyor_guidelines", dict(document_role="surveyor_guidelines", authority_tier=3)),
        (r"^10_circulars/", dict(document_role="circular", authority_tier=2)),
        (r"^11_weekly_bulletins/", dict(document_role="bulletin", authority_tier=5, evidence_type="event")),
        (r"customer_faq", dict(document_role="faq", authority_tier=6, status="stale", access_class="public")),
        (r"product_brochure", dict(document_role="brochure", authority_tier=6, status="stale", access_class="public")),
        (r"06_rate_tables", dict(document_role="reference_table", authority_tier=3, evidence_type="table_row")),
        (r"07_network_garages", dict(document_role="garage_register", authority_tier=4, evidence_type="table_row")),
        (r"26_labour_rate_card", dict(document_role="reference_table", authority_tier=3, evidence_type="table_row")),
        (r"rate_card_addendum", dict(document_role="rate_card", authority_tier=2)),
        (r"12_approval_emails", dict(document_role="approval_email", authority_tier=5, evidence_type="record")),
        (r"helpline_call_transcripts", dict(document_role="transcript", authority_tier=6, evidence_type="record")),
        (r"grievance_redressal", dict(document_role="grievance_policy", authority_tier=2, access_class="public")),
        (r"^17_surveyor_field_notes/", dict(document_role="field_note", evidence_type="record")),
        (r"^18_customer_letters/", dict(document_role="customer_letter", evidence_type="record")),
        (r"^19_helpline_recordings/", dict(document_role="call_recording", evidence_type="record")),
        (r"^27_fax_inbox/", dict(document_role="fax", evidence_type="record")),
        (r"^28_customer_chats/", dict(document_role="customer_chat", evidence_type="record")),
        (r"garage_audit", dict(document_role="garage_audit", evidence_type="record")),
        (r"siu_case_summaries", dict(document_role="siu_report", evidence_type="record", access_class="siu_restricted")),
        (r"24_it_service_desk", dict(document_role="it_ticket", authority_tier=7, evidence_type="record")),
        (r"^29_regional_memos/", dict(document_role="regional_memo", authority_tier=2)),
        (r"facilities_notice", dict(document_role="notice", authority_tier=7)),
    ]
    for rx, over in rules:
        m = re.search(rx, low)
        if m:
            d.update(over)
            if d["document_role"] == "policy_wording":
                d["version"] = f"v{m.group(1)}"
            break
    if "draft" in name.lower():
        d["status"] = "draft"
    return d


# ---------------------------------------------------------------- extraction (returns units: text + locator)
FOOTER = re.compile(r"^(Fictional document created.*|.*Fictional document created for the RAGn.*|"
                    r"LaneSure General Insurance Limited (Policy wording|Add-on wording|Policy) .*|"
                    r".*Page \d+ of \d+\s*$|Insurance is not a real company\.?|General Insurance is not a real company\.?)$")


def read_derived(cfg: IngestionConfig, path: Path) -> dict | None:
    f = cfg.derived_dir / f"{source_id(path)}.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def extract_pdf(path: Path, cfg: IngestionConfig, password: str | None = None) -> tuple[list[dict], str | None]:
    from pypdf import PdfReader
    try:
        r = PdfReader(str(path))
        if r.is_encrypted:
            if not password:
                return [], "password-protected PDF; decrypted only at runtime for claims managers"
            if not r.decrypt(password):
                return [], "password-protected PDF; the configured password did not open it"
        units = [{"text": p.extract_text() or "", "page": i, "method": "pypdf", "confidence": "high"}
                 for i, p in enumerate(r.pages, 1)]
        n_images = sum(len(getattr(p, "images", []) or []) for p in r.pages)
    except Exception as e:
        return [], f"damaged or unreadable PDF ({type(e).__name__})"
    derived = read_derived(cfg, path)
    if derived and derived.get("units") and "scanned" in path.name.lower():
        ocr_pages = {du.get("page") for du in derived["units"] if du.get("text")}
        for u in units:
            if u["page"] in ocr_pages and u["text"].strip():
                log.info(json.dumps({"ingest": f"{path.name} p{u['page']}: embedded text layer replaced by own OCR"}))
                u["text"] = ""  # the scan's hidden text layer disagreed with the image (e.g. Rs 1,60,000 vs ₹1,00,000)
    has_text = any(u["text"].strip() for u in units)
    if derived and derived.get("units"):
        # Offline OCR/vision supplements pages without a text layer and embedded images (e.g. a table image).
        for du in derived["units"]:
            if not du.get("text"):
                continue
            target = next((u for u in units if u["page"] == du.get("page")), None)
            if target and target["text"].strip() and du.get("kind") != "image":
                continue
            if target and target["text"].strip() == "" and "scanned" in path.name.lower():
                target["text"] = du["text"]
                target.update(method=derived.get("method", "ocr"), confidence=du.get("confidence_label", "medium"))
                continue
            units.append({"text": du["text"], "page": du.get("page"), "method": derived.get("method", "ocr"),
                          "confidence": du.get("confidence_label", "medium"), "kind": du.get("kind", "page")})
        has_text = any(u["text"].strip() for u in units)
    if not has_text:
        reason = (derived or {}).get("reason") or "scanned PDF without a text layer; no OCR record in derived/"
        return [], reason
    if n_images and not derived:
        log.info(json.dumps({"ingest": f"{path.name}: {n_images} embedded image(s) not OCR'd yet"}))
    return [u for u in units if u["text"].strip()], None


def extract_docx(path: Path) -> tuple[list[dict], str | None]:
    """Text as it stands (tracked insertions excluded, tracked deletions kept), plus one 'proposal' unit per
    tracked change with author and date. A tracked change is a proposal, not the rule (manual 2.4)."""
    from zipfile import ZipFile
    from xml.etree import ElementTree as ET
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    parent = {c: p for p in root.iter() for c in p}

    def inside(node, tag):
        while node in parent:
            node = parent[node]
            if node.tag == W + tag:
                return node
        return None

    lines, proposals = [], []
    for para in root.iter(W + "p"):
        base, proposed, changed = [], [], False
        for node in para.iter():
            if node.tag == W + "t":
                if inside(node, "ins") is not None:
                    proposed.append(node.text or ""); changed = True
                else:
                    base.append(node.text or ""); proposed.append(node.text or "")
            elif node.tag == W + "delText":
                base.append(node.text or ""); changed = True
        text = "".join(base).strip()
        if text:
            lines.append(text)
        if changed:
            ins = next((n for n in para.iter(W + "ins")), None) or next((n for n in para.iter(W + "del")), None)
            author = ins.get(W + "author") if ins is not None else None
            date = (ins.get(W + "date") or "")[:10] if ins is not None else None
            proposals.append({"text": f"Tracked change (proposal, not accepted) by {author} on {date}.\n"
                                      f"Issued text: {text}\nProposed text: {''.join(proposed).strip()}",
                              "kind": "tracked_change", "author": author, "date": date})
    for t in root.iter(W + "tbl"):
        for row in t.iter(W + "tr"):
            cells = ["".join(x.text or "" for x in c.iter(W + "t")) for c in row.iter(W + "tc")]
            lines.append(" | ".join(cells))
    units = [{"text": "\n".join(lines), "page": None, "method": "docx_xml", "confidence": "high"}]
    units += [{**p, "page": None, "method": "docx_xml", "confidence": "high"} for p in proposals]
    return units, None


def extract_text_file(path: Path) -> tuple[list[dict], str | None]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return [{"text": raw.decode(enc), "page": None, "method": f"text:{enc}", "confidence": "high"}], None
        except UnicodeDecodeError:
            continue
    return [], "text file in an unknown encoding"


def extract_media(path: Path, cfg: IngestionConfig) -> tuple[list[dict], str | None]:
    derived = read_derived(cfg, path)
    if not derived:
        return [], "no offline extraction record in derived/ (run python -m app.rag.extract)"
    if derived.get("status") != "ok" or not any(u.get("text") for u in derived.get("units", [])):
        return [], derived.get("reason") or "extraction produced no readable text"
    units = [{"text": u["text"], "page": u.get("page"), "timestamp": u.get("timestamp"),
              "method": derived.get("method", "ocr"), "confidence": u.get("confidence_label", "medium")}
             for u in derived["units"] if u.get("text")]
    return units, None


# ---------------------------------------------------------------- structure-aware chunking
HEADINGS = [
    (re.compile(r"^(Schedule [A-Z])\b"), "{0}"),
    (re.compile(r"^(Annexure [A-Z])\b"), "{0}"),
    (re.compile(r"^(E-\d{2})\b"), "endorsement"),
    (re.compile(r"^(Situation [A-Z])\b"), "{0}"),
    (re.compile(r"^(\d{1,2}\.\d{1,2})\s+"), "section {0}"),
    (re.compile(r"^([A-Z]\d{1,2}[A-Z]?)\s+[A-Z₹]"), "clause {0}"),
    (re.compile(r"^(\d{1,2})\.\s+\S"), "numbered"),
    (re.compile(r"^#{1,4}\s+(.+)$"), "{0}"),
    (re.compile(r"^\*\*(.+?)\*\*\s*$"), "question: {0}"),
    (re.compile(r"^[-*]\s+()"), "item"),
]
CONTEXT_LINE = re.compile(r"^(Part [A-Z]\.\s.+|.+ add-on \(code [A-Z]+\)|Section [IVX]+\b.*)$")
WINDOW_WORDS = 300


def _label(kind: str, ident: str, role: str, annexure: str | None) -> str:
    if kind == "endorsement":
        return f"{annexure + ', ' if annexure else ''}endorsement {ident}"
    if kind == "item":
        return f"item {ident}"
    if kind == "numbered":
        return f"paragraph {ident}" if role in ("circular", "regional_memo", "notice", "fax", "rate_card") else f"section {ident}"
    if ident.startswith("Call "):
        return ident.split(",")[0]
    return kind.format(ident)


def split_sections(units: list[dict], role: str) -> list[dict]:
    lines = []
    for u in units:
        text = re.sub(r"\bE-\s*\n\s*(\d{2})\b", r"E-\1", u["text"])
        for ln in text.splitlines():
            s = ln.strip()
            if s and not FOOTER.match(s):
                lines.append((u, ln.rstrip()))
    sections, cur = [], None
    annexure = context = None
    items = 0
    for u, ln in lines:
        s = ln.strip()
        if CONTEXT_LINE.match(s) and len(s) < 80 and not s.endswith("."):
            context = s
            continue
        in_register = bool(cur and cur["label"] and "endorsement" in cur["label"])
        hit = None
        for rx, kind in HEADINGS:
            if in_register and kind not in ("endorsement", "{0}"):
                continue
            m = rx.match(s)
            if m:
                hit = (kind, m.group(1).strip())
                break
        if hit:
            kind, ident = hit
            if kind == "item":
                items += 1
                ident = str(items)
            if ident.startswith("Annexure"):
                annexure = ident
            elif kind in ("section {0}", "clause {0}"):
                annexure = None
            if cur and cur["lines"]:
                sections.append(cur)
            cur = {"label": _label(kind, ident, role, annexure), "unit": u, "lines": [ln], "context": context}
        else:
            if cur is None:
                cur = {"label": None, "unit": u, "lines": [], "context": context}
            cur["lines"].append(ln)
    if cur and cur["lines"]:
        sections.append(cur)
    return sections


# ---------------------------------------------------------------- enrichment
def region_of(city: str | None) -> str | None:
    for region, cities in REGIONS.items():
        if city in cities:
            return region
    return None


def enrich(text: str, base: dict, doc: dict) -> dict:
    """Chunk-level metadata from the chunk's own text. Returns field overrides plus null_reasons."""
    out, reasons = {}, {}
    # ids split across OCR lines ("CL-\n26-0001886") and ids inside file names ("chat_screenshot_CL-26-...") count too
    joined = re.sub(r"\b(CL|LS-PC)-\s*\n\s*(\d)", r"\1-\2", text)
    if (m := CLAIM_RE.search(joined)) or (m := CLAIM_RE.search(base["source_file"].replace("_", " "))):
        out["claim_no"] = m.group(0)
    if m := POLICY_RE.search(text):
        out["policy_no"] = m.group(0)
    if m := GARAGE_RE.search(text):
        out["garage_id"] = m.group(0)
    regions = [r for r in REGIONS if r.lower() in text.lower() or r.replace("Region ", "").lower() in text.lower()]
    cities = [c for c in CITIES if re.search(rf"\b{c}\b", text)]
    if regions:
        out["region"] = regions[0]
    elif doc.get("region"):
        out["region"] = doc["region"]
    if cities:
        out["city"] = cities[0] if len(cities) == 1 else ",".join(cities)
    elif doc.get("city"):
        out["city"] = doc["city"]
    low = text.lower()
    if re.search(r"\bflood|waterlogg|heavy rainfall|inundation|water entering", low):
        out["claim_cause"] = "flood"
    elif re.search(r"\bcollision\b", low):
        out["claim_cause"] = "collision"
    elif doc.get("claim_cause"):
        out["claim_cause"] = doc["claim_cause"]
    # effective dates: the chunk's own wording first, then the document's
    if m := re.search(r"(?:with effect from|effective from|from|on or after)\s+(\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2})", text):
        ds = dates_in(m.group(1))
        if ds and base["document_role"] in ("circular", "bulletin", "regional_memo", "rate_card", "manual"):
            out["effective_from"] = ds[0]
    if m := re.search(r"lapses on (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", text):
        out["effective_to"] = dates_in(m.group(1))[0]
    # Relief circulars apply to losses inside a window, whatever the issue date: the window is the validity.
    if (m := re.search(r"losses?\b[^.]{0,80}?between (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2}) and (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2})",
                       re.sub(r"\s+", " ", text))):
        out["effective_from"], out["effective_to"] = dates_in(m.group(1))[0], dates_in(m.group(2))[0]
        out["window_basis"] = "loss_date"
    if INJECTION.search(text):
        out["prompt_injection_flag"] = True
    sens = []
    if PHONE.search(text):
        sens.append("phone")
    if EMAIL.search(text):
        sens.append("email")
    if AADHAAR.search(text):
        sens.append("aadhaar")
    if re.search(r"password", low):
        sens.append("credential")
    out["sensitive_fields"] = tuple(sens)
    for f, why in (("region", "not stated in the chunk or document"), ("city", "no city named"),
                   ("claim_cause", "applies to every cause"), ("effective_to", "open-ended")):
        if f not in out and not base.get(f):
            reasons[f] = why
    if not out.get("effective_from") and not base.get("effective_from"):
        reasons["effective_from"] = "no effective date stated; issued date applies" if base.get("issued_date") else "no date in source"
    return out, reasons


def doc_header(text: str, role: str, name: str) -> dict:
    """Document-level dates, ids and scope from the first page."""
    h = {}
    head = text[:1500]
    if m := re.search(r"Date:\s*(\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", head):
        h["issued_date"] = dates_in(m.group(1))[0]
    elif m := re.search(r"(?:Effective|Approved|last updated|Reviewed)\s+(\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", head):
        h["issued_date"] = dates_in(m.group(1))[0]
    if m := re.search(r"week of (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", head):
        h["issued_date"] = dates_in(m.group(1))[0]
    if role == "policy_wording":
        if m := re.search(r"commence on or after (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", text):
            h["effective_from"] = dates_in(m.group(1))[0]
        if m := re.search(r"on or before (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", text[:3000]):
            h["effective_to"] = dates_in(m.group(1))[0]
    if role == "rate_card" and (m := re.search(r"start on or after (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", text)):
        h["effective_from"] = dates_in(m.group(1))[0]
    if role in ("circular", "regional_memo"):
        cid = CIRCULAR_ID.search(name.replace("_", "-")) or re.search(r"(?:Circular|Memo)\s+(\S+)", head)
        h["doc_id"] = (f"LS/CL/{cid.group(1)}/{int(cid.group(2))}" if cid and cid.re is CIRCULAR_ID else
                       (cid.group(1) if cid else name))
        subj = re.search(r"Subject:\s*(.+)", head)
        h["context"] = f"{h['doc_id']} ({h.get('issued_date', 'undated')})" + (f": {subj.group(1).strip()}" if subj else "")
        if m := re.search(r"With effect from (\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})", text):
            h["effective_from"] = dates_in(m.group(1))[0]
        elif h.get("issued_date"):
            h["effective_from"] = h["issued_date"]  # a circular without a stated start takes effect on its date
        flat = re.sub(r"\s+", " ", text)
        if (w := re.search(r"losses?\b[^.]{0,80}?between (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2}) and (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2})", flat)):
            h["effective_from"], h["effective_to"] = dates_in(w.group(1))[0], dates_in(w.group(2))[0]
            h["window_basis"] = "loss_date"
        elif (w := re.search(r"intimated on or after (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2})(?: and before (\d{1,2}\s+[A-Z][a-z]+,?\s+20\d{2}))?", flat)):
            h["effective_from"] = dates_in(w.group(1))[0]
            h["effective_to"] = dates_in(w.group(2))[0] if w.group(2) else None
            h["window_basis"] = "intimation_date"
        # Scope comes from the addressee and subject lines, not from regions merely mentioned in the body.
        scope = " ".join(re.findall(r"(?m)^(?:To|Subject):.*$", head)).lower().replace("reg1on", "region")
        regions = [r for r in REGIONS if r.lower() in scope]
        if regions:
            h["region"] = regions[0]
    return h


# ---------------------------------------------------------------- per-file → chunks
def _meta(path: Path, rel: str, doc: dict, **kw) -> EvidenceMetadata:
    reasons = kw.pop("null_reasons", {})
    fields = dict(
        source_id=source_id(path), source_file=path.name, source_path=f"data/documents/{rel}",
        document_role=doc["document_role"], evidence_type=doc["evidence_type"], authority_tier=doc["authority_tier"],
        status=doc["status"], insurer=doc["insurer"], access_class=doc["access_class"],
        version=doc.get("version"), policy_version=doc.get("version"),
        issued_date=doc.get("issued_date"), effective_from=doc.get("effective_from"), effective_to=doc.get("effective_to"),
        region=doc.get("region"), city=doc.get("city"), context=doc.get("context"),
        window_basis=doc.get("window_basis"),
    )
    fields.update(kw)
    if not fields.get("policy_version"):
        reasons.setdefault("policy_version", "not a policy wording; applies across versions")
    fields["null_reasons"] = tuple(sorted(reasons.items()))
    return EvidenceMetadata(**fields)


def unavailable_chunk(path: Path, rel: str, doc: dict, reason: str) -> Chunk:
    claim = CLAIM_RE.search(path.name.replace("_", " "))
    ds = dates_in(path.name.replace("_", " ")) or [f"{y}-{m}-{d}" for y, m, d in ISO_DATE.findall(path.name)]
    long = ""
    if ds:
        y, mo, d = ds[0].split("-")
        long = f" ({int(d)} {MONTHS[int(mo) - 1].capitalize()} {y})"
    desc = (f"{path.name}: {doc['document_role'].replace('_', ' ')}"
            + (f" for claim {claim.group(0)}" if claim else "") + (f", dated {ds[0]}{long}" if ds else "")
            + f". Not readable: {reason}. Its contents are unknown and must not be guessed.")
    garage = GARAGE_RE.search(path.name.replace("_", " "))
    meta = _meta(path, rel, {**doc, "status": "unavailable", "evidence_type": "unavailable"}, parent_id=source_id(path),
                 claim_no=claim.group(0) if claim else None, garage_id=garage.group(0) if garage else None, issued_date=ds[0] if ds else doc.get("issued_date"),
                 extraction_method="unavailable", extraction_confidence="none",
                 null_reasons={"text": reason})
    return Chunk(chunk_id=f"{source_id(path)}#unavailable", text=desc, metadata=meta)


def chunks_for_units(path: Path, rel: str, doc: dict, units: list[dict]) -> list[Chunk]:
    role = doc["document_role"]
    full = "\n".join(u["text"] for u in units)
    doc = {**doc, **{k: v for k, v in doc_header(full, role, path.name).items() if k != "doc_id"}}
    sid = source_id(path)
    chunks: list[Chunk] = []

    def add(text: str, unit: dict, label: str | None, context: str | None, **kw):
        over, reasons = enrich(text, {"source_file": path.name, "document_role": role, **doc}, doc)
        over.update(kw)
        meta = _meta(path, rel, doc, page=unit.get("page"), clause=label, context=context or doc.get("context"),
                     section=label if label and label.startswith(("section", "paragraph", "Annexure")) else None,
                     timestamp=unit.get("timestamp"), extraction_method=unit.get("method", "direct"),
                     extraction_confidence=unit.get("confidence", "high"), null_reasons=reasons, **over)
        if not meta.parent_id:  # every chunk links to its document; table rows link to their table section
            meta = replace(meta, parent_id=sid)
        chunks.append(Chunk(chunk_id=f"{sid}#{len(chunks)}", text=text.strip(), metadata=meta, ordinal=len(chunks)))
        return chunks[-1]

    proposals = [u for u in units if u.get("kind") == "tracked_change"]
    units = [u for u in units if u.get("kind") != "tracked_change"]
    sections = split_sections(units, role)
    structured = sum(1 for s in sections if s["label"]) >= 2
    if not structured:
        words = [(u, w) for u in units for w in u["text"].split()]
        for i in range(0, len(words), WINDOW_WORDS):
            win = words[i:i + WINDOW_WORDS]
            add(" ".join(w for _, w in win), win[0][0], None, None)
    for s in (sections if structured else []):
        text = "\n".join(s["lines"]).strip()
        if len(text) < 15:
            continue
        label = s["label"]
        kw = {}
        if label and "endorsement" in label:  # Annexure C register row: status and date are per row
            amended = re.search(r"E-\d{2}\s+(\d{1,2}\.\d{1,2}|Annexure\s+[A-Z])", re.sub(r"\s+", " ", text))
            ds = dates_in(re.sub(r"\s+", " ", text))
            kw["effective_from"] = ds[0] if ds else None
            flat = re.sub(r"\s+", " ", text)
            if re.search(r"Proposed, not approved|Proposed\b", flat):
                kw["status"] = "proposed"
            elif re.search(r"Withdrawn on", flat):
                kw["status"] = "withdrawn"
                kw["effective_to"] = ds[1] if len(ds) > 1 else None
            if amended:
                target = amended.group(1)
                tlabel = f"section {target}" if target[0].isdigit() else target
                kw["relations"] = (("amends", f"{path.name}#{tlabel}"),)
            kw["evidence_type"] = "rule"
        if role == "bulletin" and label and label.startswith("item"):
            ds = dates_in(text)
            kw["effective_from"] = ds[0] if ds else doc.get("issued_date")
            kw["evidence_type"] = "event"
        if role == "manual" and label and re.match(r"section 1\.\d+$", label):
            kw["evidence_type"] = "definition"
        parent = add(text, s["unit"], label, s["context"], **kw)
        if label and label.startswith("Schedule") and len(s["lines"]) > 3:
            header = s["lines"][0].strip()
            for row in s["lines"][1:]:
                if re.search(r"\d|Nil", row):
                    add(f"{header}\n{row.strip()}", s["unit"], label, s["context"], parent_id=parent.chunk_id,
                        evidence_type="table_row")
    for p in proposals:
        add(p["text"], p, f"tracked change {p.get('date') or ''}".strip(), "Tracked change (proposal)",
            status="proposed", evidence_type="proposal")
    return chunks


def eval_formula(formula: str, wb, sheet) -> float | None:
    """Evaluate simple spreadsheet formulas (cell refs, cross-sheet refs, + - * /, ROUND). Anything else -> None."""
    expr = formula.lstrip("=")

    def ref(m):
        sh = m.group(1) or m.group(2)
        ws = wb[sh] if sh else sheet
        v = ws[m.group(3).replace("$", "")].value
        if isinstance(v, str) and v.startswith("="):
            v = eval_formula(v, wb, ws)
        return repr(float(v)) if isinstance(v, (int, float)) else "None"

    expr = re.sub(r"(?:'([^']+)'!|([A-Za-z_][\w]*)!)?(\$?[A-Z]{1,2}\$?\d+)", ref, expr)
    expr = re.sub(r"\bROUND\(", "_round(", expr, flags=re.I)
    if "None" in expr or not re.fullmatch(r"[\d\s.+\-*/(),_round]+", expr):
        return None
    try:
        return eval(expr, {"__builtins__": {}}, {"_round": lambda x, n=0: round(x + 1e-9, int(n))})  # noqa: S307
    except Exception:
        return None


def chunks_for_xlsx(path: Path, rel: str, doc: dict) -> list[Chunk]:
    """One chunk per row: sheet, visibility, headers, cached values and formula text. Hidden sheets included and flagged."""
    from openpyxl import load_workbook
    wb_f = load_workbook(path, data_only=False)
    wb_v = load_workbook(path, data_only=True)
    sid, chunks = source_id(path), []
    title_dates = dates_in(path.name.replace("_", " ")) or [f"{y}-{m}-{d}" for y, m, d in ISO_DATE.findall(path.name)]
    for ws_f in wb_f.worksheets:
        ws_v = wb_v[ws_f.title]
        rows_f = list(ws_f.iter_rows())
        rows_v = list(ws_v.iter_rows(values_only=True))
        header_idx = next((i for i, r in enumerate(rows_v) if sum(v is not None for v in r) >= 2), None)
        if header_idx is None:
            continue
        headers = [str(v) if v is not None else "" for v in rows_v[header_idx]]
        title = " ".join(str(v) for r in rows_v[:header_idx] for v in r if v)
        hidden = ws_f.sheet_state != "visible"
        status = doc["status"]
        if re.search(r"superseded", ws_f.title, re.I):
            status = "superseded"
        start_row = header_idx + 1
        if not any(isinstance(v, (int, float)) for v in rows_v[header_idx]) is False:
            start_row = header_idx  # a sheet with no header row (e.g. Multipliers): every row is data
        for i in range(start_row, len(rows_v)):
            vals = rows_v[i]
            if not any(v is not None for v in vals):
                continue
            cells = rows_f[i]
            formulas = [f"{c.coordinate}: {c.value}" for c in cells if isinstance(c.value, str) and c.value.startswith("=")]
            computed = {}
            for j, c in enumerate(cells):
                if vals[j] is None and isinstance(c.value, str) and c.value.startswith("="):
                    v = eval_formula(c.value, wb_f, ws_f)
                    if v is not None:
                        computed[j] = int(v) if float(v).is_integer() else v
            vals = [computed.get(j, v) for j, v in enumerate(vals)]
            pairs = [f"{h or f'col{j + 1}'} = {v}" + (" (computed from formula)" if j in computed else "")
                     for j, (h, v) in enumerate(zip(headers, vals)) if v is not None]
            text = (f"{path.name} | sheet {ws_f.title}{' (' + ws_f.sheet_state + ')' if hidden else ''}"
                    + (f" | {title}" if title else "") + f"\n{'; '.join(pairs)}"
                    + (f"\nformulas: {'; '.join(formulas)}" if formulas else ""))
            rng = f"{cells[0].coordinate}:{cells[-1].coordinate}"
            over, reasons = enrich(text, {"source_file": path.name, "document_role": doc["document_role"]}, doc)
            meta = _meta(path, rel, {**doc, "status": status}, sheet=ws_f.title, cell_range=rng, parent_id=sid,
                         issued_date=title_dates[0] if title_dates else None,
                         extraction_method="openpyxl" + ("+hidden_sheet" if hidden else ""),
                         null_reasons=reasons, **over)
            chunks.append(Chunk(chunk_id=f"{sid}#{len(chunks)}", text=text, metadata=meta, ordinal=len(chunks)))
    return chunks


def chunks_for_csv(path: Path, rel: str, doc: dict) -> list[Chunk]:
    units, problem = extract_text_file(path)
    if problem:
        return [unavailable_chunk(path, rel, doc, problem)]
    raw = units[0]["text"]
    delim = ";" if raw.splitlines()[0].count(";") > raw.splitlines()[0].count(",") else ","
    rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
    header, chunks, sid = rows[0], [], source_id(path)
    for i, row in enumerate(rows[1:], start=2):
        if not any(row):
            continue
        text = "; ".join(f"{h} = {v}" for h, v in zip(header, row) if v)
        # Credentials are never indexed, whoever asks (e.g. the SIU PDF password in an IT ticket).
        text = CREDENTIAL.sub(lambda m: m.group(1) + "[REDACTED]", text)
        over, reasons = enrich(text, {"source_file": path.name, "document_role": doc["document_role"]}, doc)
        ds = dates_in(text) or [f"{y}-{m}-{d}" for y, m, d in ISO_DATE.findall(text)]
        meta = _meta(path, rel, doc, clause=f"row {i}", issued_date=ds[0] if ds else None, parent_id=sid,
                     extraction_method=units[0]["method"], null_reasons=reasons, **over)
        chunks.append(Chunk(chunk_id=f"{sid}#{len(chunks)}", text=text, metadata=meta, ordinal=len(chunks)))
    return chunks


def ingest_file(path: Path, cfg: IngestionConfig, docs_root: Path) -> list[Chunk]:
    rel = path.relative_to(docs_root).as_posix()
    doc = classify(rel, path.name)
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            pw = os.environ.get("SIU_PDF_PASSWORD") if (cfg.include_secrets and doc["access_class"] == "siu_restricted") else None
            units, problem = extract_pdf(path, cfg, pw)
        elif ext == ".docx":
            units, problem = extract_docx(path)
        elif ext in (".md", ".txt"):
            units, problem = extract_text_file(path)
        elif ext == ".xlsx":
            return chunks_for_xlsx(path, rel, doc)
        elif ext == ".csv":
            return chunks_for_csv(path, rel, doc)
        elif ext in (".png", ".jpg", ".jpeg", ".wav", ".mp3", ".m4a"):
            units, problem = extract_media(path, cfg)
        else:
            units, problem = [], f"unsupported file type {ext}"
    except Exception as e:  # a broken file must never stop ingestion
        units, problem = [], f"could not be read ({type(e).__name__})"
    if problem or not units:
        return [unavailable_chunk(path, rel, doc, problem or "no text")]
    return chunks_for_units(path, rel, doc, units)


def ingest_data_room(config: IngestionConfig) -> list[Chunk]:
    docs_root = Path(config.data_dir) / "documents"
    chunks: list[Chunk] = []
    for path in sorted(p for p in docs_root.rglob("*") if p.is_file()):
        rel = path.relative_to(docs_root)
        if not config.include_archive and rel.parts[0] == "_archive":
            continue
        if path.name.startswith("."):
            continue
        chunks.extend(ingest_file(path, config, docs_root))
    return chunks
