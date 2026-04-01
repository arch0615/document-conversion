"""Extract metadata from various file types: EML, DOC, PDF."""

import email
import email.utils
import email.header
import os
import re
import subprocess
from datetime import datetime
from dateutil import parser as dateparser


def decode_header_value(value):
    """Decode an email header value that may be encoded."""
    if value is None:
        return "not available"
    decoded_parts = email.header.decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return " ".join(result).strip() or "not available"


def parse_email_date(date_str):
    """Parse email date string into datetime object."""
    if not date_str:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(date_str)
        return parsed
    except Exception:
        pass
    try:
        return dateparser.parse(date_str, fuzzy=True)
    except Exception:
        return None


def extract_eml_metadata(filepath):
    """Extract metadata from an .eml file."""
    with open(filepath, "rb") as f:
        msg = email.message_from_bytes(f.read())

    date_str = msg.get("Date")
    date_obj = parse_email_date(date_str)

    sender = decode_header_value(msg.get("From"))
    recipient = decode_header_value(msg.get("To"))
    subject = decode_header_value(msg.get("Subject"))

    # Extract attachments info
    attachments = []
    if msg.is_multipart():
        for part in msg.walk():
            content_disposition = str(part.get("Content-Disposition", ""))
            if "attachment" in content_disposition:
                filename = part.get_filename()
                if filename:
                    attachments.append(decode_header_value(filename))
            elif part.get_content_type() not in (
                "text/plain", "text/html", "multipart/mixed",
                "multipart/alternative", "multipart/related"
            ):
                filename = part.get_filename()
                if filename:
                    attachments.append(decode_header_value(filename))

    return {
        "date": date_obj,
        "date_str": date_obj.strftime("%d/%m/%Y") if date_obj else "not available",
        "sender": sender,
        "recipient": recipient,
        "subject": subject,
        "attachments": attachments,
        "type": "eml",
    }


def extract_pdf_metadata(filepath):
    """Extract metadata from a PDF file using PyMuPDF."""
    import fitz

    doc = fitz.open(filepath)
    meta = doc.metadata or {}

    date_obj = None
    for key in ("creationDate", "modDate"):
        raw = meta.get(key, "")
        if raw:
            cleaned = re.sub(r"^D:", "", raw)
            cleaned = re.sub(r"['\+\-Z].*$", "", cleaned)
            try:
                date_obj = datetime.strptime(cleaned[:8], "%Y%m%d")
                break
            except Exception:
                pass

    author = meta.get("author", "").strip() or "not available"
    title = meta.get("title", "").strip() or "not available"
    page_count = len(doc)

    # For scanned PDFs with no text metadata, try to get first line of text
    # from the page as a description
    if title == "not available":
        try:
            text = doc[0].get_text("text").strip()
            if text:
                # Use first meaningful line as subject
                for line in text.split("\n"):
                    line = line.strip()
                    if len(line) > 3:
                        title = line[:80]
                        break
        except Exception:
            pass

    # If still no title and it's a scanned doc, note that
    if title == "not available" and page_count > 0:
        images = doc[0].get_images()
        if images:
            title = "(scanned document)"

    doc.close()

    return {
        "date": date_obj,
        "date_str": date_obj.strftime("%d/%m/%Y") if date_obj else "not available",
        "sender": author,
        "recipient": "not available",
        "subject": title,
        "attachments": [],
        "type": "pdf",
        "page_count": page_count,
    }


def extract_doc_metadata(filepath):
    """Extract metadata from a .doc/.docx file using OLE parsing."""
    date_obj = None
    author = "not available"
    title = "not available"

    ext = os.path.splitext(filepath)[1].lower()

    # Try OLE parsing for .doc files
    if ext == ".doc":
        try:
            import olefile
            ole = olefile.OleFileIO(filepath)
            meta = ole.get_metadata()

            if meta.author:
                author = meta.author.decode("utf-8", errors="replace") if isinstance(meta.author, bytes) else str(meta.author)

            if meta.title:
                title = meta.title.decode("utf-8", errors="replace") if isinstance(meta.title, bytes) else str(meta.title)

            # Try create_time first, then last_saved_time
            for dt_field in (meta.create_time, meta.last_saved_time):
                if dt_field and dt_field.year > 1900:
                    date_obj = dt_field
                    break

            ole.close()
        except Exception:
            pass

    # Fallback: try strings extraction for any remaining fields
    if not date_obj or author == "not available":
        try:
            result = subprocess.run(
                ["strings", filepath],
                capture_output=True, text=True, timeout=10
            )
            output = result.stdout[:5000]

            # Try to find date patterns (DD/MM/YYYY, YYYY-MM-DD, etc.)
            if not date_obj:
                for pattern, fmt in [
                    (r'\b(\d{2})[/.](\d{2})[/.](\d{4})\b', "%d/%m/%Y"),
                    (r'\b(\d{4})-(\d{2})-(\d{2})\b', "%Y-%m-%d"),
                ]:
                    match = re.search(pattern, output)
                    if match:
                        try:
                            date_obj = datetime.strptime(match.group(), fmt.replace("/", match.group()[2]))
                            break
                        except Exception:
                            pass
        except Exception:
            pass

    return {
        "date": date_obj,
        "date_str": date_obj.strftime("%d/%m/%Y") if date_obj else "not available",
        "sender": author if author else "not available",
        "recipient": "not available",
        "subject": title if title else "not available",
        "attachments": [],
        "type": "doc",
    }


def extract_metadata(filepath):
    """Extract metadata from any supported file type."""
    ext = os.path.splitext(filepath)[1].lower()
    basename = os.path.basename(filepath)

    if ext == ".eml":
        meta = extract_eml_metadata(filepath)
    elif ext == ".pdf":
        meta = extract_pdf_metadata(filepath)
    elif ext in (".doc", ".docx"):
        meta = extract_doc_metadata(filepath)
    else:
        meta = {
            "date": None,
            "date_str": "not available",
            "sender": "not available",
            "recipient": "not available",
            "subject": "not available",
            "attachments": [],
            "type": ext.lstrip("."),
        }

    meta["filename"] = basename
    return meta
