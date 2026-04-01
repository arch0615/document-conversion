"""Duplicate detection for documents — exact hash + near-duplicate by content similarity."""

import hashlib
import os
import email
import re
from difflib import SequenceMatcher


def file_hash(filepath):
    """Compute MD5 hash of a file."""
    h = hashlib.md5()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_text_for_comparison(filepath):
    """Extract a text fingerprint from a file for similarity comparison."""
    ext = os.path.splitext(filepath)[1].lower()

    if ext == ".eml":
        return _eml_fingerprint(filepath)
    elif ext == ".pdf":
        return _pdf_fingerprint(filepath)
    elif ext in (".doc", ".docx"):
        return _doc_fingerprint(filepath)
    else:
        return _binary_fingerprint(filepath)


def _eml_fingerprint(filepath):
    """Extract email fingerprint: subject + sender + date + body snippet."""
    try:
        with open(filepath, "rb") as f:
            msg = email.message_from_bytes(f.read())

        parts = []
        parts.append(str(msg.get("Subject", "")).lower().strip())
        parts.append(str(msg.get("From", "")).lower().strip())
        parts.append(str(msg.get("Date", "")).strip())

        # Extract body text
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    disposition = str(part.get("Content-Disposition", ""))
                    if "attachment" not in disposition:
                        payload = part.get_payload(decode=True)
                        if payload:
                            body += payload.decode(
                                part.get_content_charset() or "utf-8",
                                errors="replace"
                            )
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                body = payload.decode(
                    msg.get_content_charset() or "utf-8",
                    errors="replace"
                )

        # Normalize whitespace
        body = re.sub(r'\s+', ' ', body.strip())[:500]
        parts.append(body)
        return " ".join(parts)

    except Exception:
        return _binary_fingerprint(filepath)


def _pdf_fingerprint(filepath):
    """Extract text fingerprint from a PDF."""
    try:
        import fitz
        doc = fitz.open(filepath)
        text = ""
        for page in doc:
            text += page.get_text("text")
            if len(text) > 500:
                break
        doc.close()
        return re.sub(r'\s+', ' ', text.strip())[:500]
    except Exception:
        return _binary_fingerprint(filepath)


def _doc_fingerprint(filepath):
    """Extract text fingerprint from a DOC file."""
    try:
        import subprocess
        result = subprocess.run(
            ["strings", filepath],
            capture_output=True, text=True, timeout=10
        )
        text = result.stdout[:1000]
        return re.sub(r'\s+', ' ', text.strip())[:500]
    except Exception:
        return _binary_fingerprint(filepath)


def _binary_fingerprint(filepath):
    """Fallback: use file size + first 512 bytes as fingerprint."""
    try:
        size = os.path.getsize(filepath)
        with open(filepath, "rb") as f:
            head = f.read(512)
        return f"size:{size}:head:{head.hex()}"
    except Exception:
        return ""


def text_similarity(text1, text2):
    """Compute similarity ratio between two text strings (0.0 to 1.0)."""
    if not text1 or not text2:
        return 0.0
    return SequenceMatcher(None, text1, text2).ratio()


def find_duplicates(file_list, similarity_threshold=0.85):
    """
    Find duplicate files using two strategies:
    1. Exact duplicates by MD5 hash
    2. Near-duplicates by content similarity (>= threshold)

    Returns (unique_files, duplicates_list).
    """
    if not file_list:
        return [], []

    # Phase 1: Exact hash duplicates
    hash_map = {}
    for filepath in file_list:
        h = file_hash(filepath)
        if h in hash_map:
            existing = hash_map[h]
            if os.path.getsize(filepath) > os.path.getsize(existing):
                hash_map[h] = filepath
        else:
            hash_map[h] = filepath

    after_exact = list(hash_map.values())
    exact_dups = [f for f in file_list if f not in after_exact]

    # Phase 2: Near-duplicate detection on remaining files
    # Extract text fingerprints
    fingerprints = {}
    for filepath in after_exact:
        fingerprints[filepath] = extract_text_for_comparison(filepath)

    unique = []
    near_dups = []

    for filepath in after_exact:
        fp = fingerprints[filepath]
        is_near_dup = False

        for kept_file in unique:
            kept_fp = fingerprints[kept_file]
            sim = text_similarity(fp, kept_fp)

            if sim >= similarity_threshold:
                # Near-duplicate found — keep the larger (better quality) one
                if os.path.getsize(filepath) > os.path.getsize(kept_file):
                    unique.remove(kept_file)
                    near_dups.append(kept_file)
                    unique.append(filepath)
                else:
                    near_dups.append(filepath)
                is_near_dup = True
                break

        if not is_near_dup:
            unique.append(filepath)

    all_duplicates = exact_dups + near_dups
    return unique, all_duplicates
