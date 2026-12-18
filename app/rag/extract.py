"""Offline extraction for scans, images and audio. Runs on a laptop, never in the container.

    python -m app.rag.extract                 # OCR every scan/image; audio if faster-whisper is installed
    python -m app.rag.extract --vision FILE   # also read FILE with a free vision model (handwriting)

Writes derived/<source_id>.json:
  {"source_file", "source_path", "sha256", "method", "status": "ok"|"unavailable", "reason",
   "units": [{"page"|"timestamp", "kind", "text", "confidence", "confidence_label"}], "created"}

Nothing is invented: OCR text is stored as read, with its confidence. If a tool is missing, or the text is
too poor to trust, the record is 'unavailable' with the reason and no text.
"""
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .ingest import DERIVED_DIR, ROOT, source_id

DOCS = ROOT / "data" / "documents"
MIN_CONF = 45          # mean word confidence below this is not trusted
MIN_WORDS = 8


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def label(conf: float) -> str:
    return "high" if conf >= 85 else "medium" if conf >= 65 else "low"


def tesseract(image: Path, psm: int = 3) -> tuple[str, float, int]:
    """Return (text, mean word confidence, word count) from Tesseract TSV output."""
    out = subprocess.run(["tesseract", str(image), "stdout", "-l", "eng", "--psm", str(psm), "tsv"],
                         capture_output=True, text=True, timeout=120)
    rows = list(csv.DictReader(io.StringIO(out.stdout), delimiter="\t", quoting=csv.QUOTE_NONE))
    words = [r for r in rows if r.get("text", "").strip() and float(r.get("conf", -1)) >= 0]
    conf = sum(float(r["conf"]) for r in words) / len(words) if words else 0.0
    lines: dict[tuple, list[str]] = {}
    for r in words:
        lines.setdefault((int(r["block_num"]), int(r["par_num"]), int(r["line_num"])), []).append(r["text"])
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    return text, conf, len(words)


def ocr_unit(image: Path, **loc) -> dict:
    text, conf, n = tesseract(image)
    unit = {**loc, "kind": loc.pop("kind", "page") if "kind" in loc else "page", "confidence": round(conf, 1),
            "confidence_label": label(conf), "words": n}
    if n < MIN_WORDS or conf < MIN_CONF:
        unit.update(text="", unreadable=f"OCR confidence {conf:.0f} over {n} words is too low to trust")
    else:
        unit["text"] = text
    return unit


ID_NUMBERS = [re.compile(r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?(\d{4})(?![\w-])"),   # Aadhaar
              re.compile(r"\b[A-Z]{5}\d(\d{3}[A-Z])\b")]                       # PAN


def redact_ids(text: str) -> str:
    """No role may ever see a full Aadhaar/PAN (manual 9.4), so derived text keeps only the last four characters."""
    for rx in ID_NUMBERS:
        text = rx.sub(lambda m: "XXXX-XXXX-" + m.group(1) if len(m.group(1)) == 4 and m.group(1).isdigit() else "XXXXXX" + m.group(1), text)
    return text


RUPEE_MISREAD = [(re.compile(r"[%¥]\s?(?=\d{1,3}(?:,\d{2,3})+\b)"), "₹"),          # %5,00,000 / ¥75,000
                 (re.compile(r"(?<=\bup to )2 (?=\d{1,2},\d{2},\d{3}\b)"), "₹"),  # "up to 2 1,00,000"
                 (re.compile(r"(?<=\babove )% ?(?=\d)"), "₹")]
SPOKEN_CLAIM = re.compile(r"\bCL-?(\d{2})-?(\d{7})\b")


def normalise(text: str) -> tuple[str, list[str]]:
    """OCR/ASR clean-ups that change formatting only, never digits: misread ₹ signs, spoken claim numbers."""
    notes = []
    for rx, rep in RUPEE_MISREAD:
        text, n = rx.subn(rep, text)
        if n:
            notes.append(f"{n} misread rupee sign(s) normalised")
    text, n = SPOKEN_CLAIM.subn(lambda m: f"CL-{m.group(1)}-{m.group(2)}", text)
    if n:
        notes.append(f"{n} claim number(s) normalised to CL-NN-NNNNNNN")
    return text, notes


def record(path: Path, method: str, units: list[dict], reason: str | None = None) -> dict:
    for u in units:
        if u.get("text"):
            u["text"], notes = normalise(redact_ids(u["text"]))
            if notes:
                u["normalised"] = notes
    ok = any(u.get("text") for u in units)
    if not ok and not reason:
        reasons = [u.get("unreadable") for u in units if u.get("unreadable")]
        reason = "; ".join(reasons) or "no text extracted"
    return {"source_file": path.name, "source_path": f"data/documents/{path.relative_to(DOCS).as_posix()}",
            "sha256": sha(path), "method": method, "status": "ok" if ok else "unavailable",
            "reason": None if ok else reason, "units": units, "created": dt.datetime.now().isoformat(timespec="seconds")}


def pdf_needs(path: Path) -> tuple[list[int], int]:
    from pypdf import PdfReader
    r = PdfReader(str(path))
    if r.is_encrypted:
        return [], 0
    empty = [i for i, p in enumerate(r.pages, 1) if not (p.extract_text() or "").strip()]
    images = sum(len(p.images) for p in r.pages)
    return empty, images


def extract_pdf(path: Path) -> dict | None:
    try:
        empty, n_images = pdf_needs(path)
    except Exception as e:
        return record(path, "none", [], f"PDF could not be opened ({type(e).__name__})")
    if not empty and not n_images:
        return None
    if not shutil.which("tesseract") or not shutil.which("pdftoppm"):
        return record(path, "none", [], "tesseract/pdftoppm not installed on the extraction machine")
    units = []
    with tempfile.TemporaryDirectory() as tmp:
        for page in empty:
            out = Path(tmp) / f"p{page}"
            subprocess.run(["pdftoppm", "-r", "300", "-gray", "-png", "-f", str(page), "-l", str(page), "-singlefile",
                            str(path), str(out)], check=True, capture_output=True, timeout=120)
            units.append(ocr_unit(out.with_suffix(".png"), page=page, kind="page"))
        if n_images:
            from pypdf import PdfReader
            for pno, p in enumerate(PdfReader(str(path)).pages, 1):
                for k, img in enumerate(p.images):
                    f = Path(tmp) / f"img{pno}_{k}{Path(img.name).suffix or '.png'}"
                    f.write_bytes(img.data)
                    units.append(ocr_unit(f, page=pno, kind="image"))
    # A scanned page is usually also its own embedded image: keep the better reading per page (words x confidence).
    best: dict[int, dict] = {}
    for u in units:
        if u["page"] in empty:
            score = (u.get("words") or 0) * (u.get("confidence") or 0) * (1 if u.get("text") else 0)
            if u["page"] not in best or score > best[u["page"]]["_score"]:
                best[u["page"]] = {**u, "_score": score}
    units = [u for u in units if u["page"] not in empty] + [{k: v for k, v in b.items() if k != "_score"} for b in best.values()]
    return record(path, "tesseract", units)


def extract_image(path: Path) -> dict:
    if not shutil.which("tesseract"):
        return record(path, "none", [], "tesseract not installed on the extraction machine")
    unit = ocr_unit(path, page=1, kind="image")
    if "17_Surveyor_Field_Notes" in str(path) and unit.get("text"):
        # Tesseract is not reliable on handwriting or struck-through figures: keep the text, but never as high confidence.
        unit["confidence_label"] = "low"
        unit["note"] = "handwritten: OCR not reliable for handwriting or strike-throughs; use --vision"
    return record(path, "tesseract", [unit])


def extract_audio(path: Path) -> dict:
    try:
        from faster_whisper import WhisperModel  # noqa: F401
    except ImportError:
        return record(path, "none", [], "audio transcription (faster-whisper) not installed on the extraction machine")
    from faster_whisper import WhisperModel
    model = WhisperModel(os.environ.get("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")
    audio = str(path)
    if path.suffix.lower() == ".wav":  # plain PCM: read it directly (avoids a PyAV dependency mismatch)
        import wave
        import numpy as np
        with wave.open(str(path)) as w:
            if w.getsampwidth() == 2 and w.getframerate() == 16000:
                pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
                if w.getnchannels() > 1:
                    pcm = pcm.reshape(-1, w.getnchannels()).mean(axis=1)
                audio = pcm.astype(np.float32) / 32768.0
    segments, info = model.transcribe(audio, language="en", vad_filter=False)
    units = []
    for s in segments:
        conf = max(0.0, min(100.0, 100 * (1 + s.avg_logprob)))  # rough 0-100 from average log-probability
        mm, ss = divmod(int(s.start), 60)
        units.append({"timestamp": f"{mm:02d}:{ss:02d}", "kind": "segment", "text": s.text.strip(),
                      "confidence": round(conf, 1), "confidence_label": label(conf)})
    return record(path, f"faster-whisper:{os.environ.get('WHISPER_MODEL', 'small')}", units)


VISION_PROMPT = ("Transcribe all text in this image exactly as written, line by line. Do not guess or fill in "
                 "anything you cannot read: write [illegible] instead. If a word or number is struck through, write "
                 "it as [struck: ...] and write any correction next to it as [correction: ...]. Output only the "
                 "transcription.")


def extract_vision(path: Path) -> dict:
    """One call to a free vision model on OpenRouter (key from app/.env). Stored as method vision_llm."""
    import app.core.config  # noqa: F401  loads app/.env
    mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    if os.environ.get("ANTHROPIC_API_KEY"):
        from app.core import llm_claude
        try:
            text = llm_claude.describe_image(path.read_bytes(), mime, VISION_PROMPT)
        except Exception as e:
            return record(path, f"vision_llm:{llm_claude.model()}", [], f"vision model failed ({type(e).__name__})")
        unit = {"page": 1, "kind": "image", "text": text, "confidence": None, "confidence_label": "medium"}
        return record(path, f"vision_llm:{llm_claude.model()}", [unit] if text else [])
    from openai import OpenAI
    key = os.environ.get("OPENROUTER_API_KEY")
    model = os.environ.get("VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free")
    if not key:
        return record(path, "none", [], "no OPENROUTER_API_KEY for the vision model")
    mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode()
    try:
        out = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key, timeout=60, max_retries=0).chat.completions.create(
            model=model, temperature=0, max_tokens=800, extra_body={"reasoning": {"enabled": False}},
            messages=[{"role": "user", "content": [{"type": "text", "text": VISION_PROMPT},
                                                   {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}])
        text = (out.choices[0].message.content or "").strip()
    except Exception as e:
        return record(path, f"vision_llm:{model}", [], f"vision model failed ({type(e).__name__}: {str(e)[:80]})")
    unit = {"page": 1, "kind": "image", "text": text, "confidence": None, "confidence_label": "medium"}
    return record(path, f"vision_llm:{model}", [unit] if text else [])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--vision", nargs="*", default=[], help="files (names) to read with the vision model instead of OCR")
    ap.add_argument("--only", nargs="*", default=[], help="limit to these file names")
    a = ap.parse_args(argv)
    DERIVED_DIR.mkdir(exist_ok=True)
    done = []
    for path in sorted(p for p in DOCS.rglob("*") if p.is_file() and "_archive" not in p.parts):
        if a.only and path.name not in a.only:
            continue
        ext = path.suffix.lower()
        if path.name in a.vision:
            rec = extract_vision(path)
        elif ext == ".pdf":
            rec = extract_pdf(path)
        elif ext in (".png", ".jpg", ".jpeg"):
            rec = extract_image(path)
        elif ext in (".wav", ".mp3", ".m4a"):
            rec = extract_audio(path)
        else:
            continue
        if rec is None:
            continue
        out = DERIVED_DIR / f"{source_id(path)}.json"
        out.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
        confs = [u.get("confidence") for u in rec["units"] if u.get("confidence") is not None]
        done.append((path.name, rec["status"], rec["method"], confs, rec.get("reason")))
    for name, status, method, confs, reason in done:
        print(f"{status:11} {method:28} conf={confs} {name}" + (f"  ({reason})" if reason else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
