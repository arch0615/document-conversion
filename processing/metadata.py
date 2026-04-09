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
    """Extract metadata from a .doc/.docx file."""
    date_obj = None
    author = "not available"
    title = "not available"

    ext = os.path.splitext(filepath)[1].lower()

    # Try python-docx for .docx files
    if ext == ".docx":
        try:
            from docx import Document
            doc = Document(filepath)
            props = doc.core_properties

            if props.author:
                author = props.author
            if props.title:
                title = props.title

            # Try created date, then modified
            for dt in (props.created, props.modified):
                if dt and hasattr(dt, 'year') and dt.year > 1900:
                    date_obj = dt
                    break
        except Exception:
            pass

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


def extract_date_from_filename(filename):
    """
    Try to extract a date from the filename.
    Handles patterns like:
      07.02.16.docx -> 07/02/2016
      Screenshot 2022-09-05 at 16.26.56.png -> 05/09/2022
      WhatsApp Image 2025-09-26 at 12.05.17.jpeg -> 26/09/2025
      28.04.23 Citation.pdf -> 28/04/2023
      140814 Lettre.pdf -> 14/08/2014
      150420 Lettre.docx -> 15/04/2020 (YYMMDD)
    """
    name = os.path.splitext(filename)[0]

    # Pattern: DD.MM.YY or DD.MM.YYYY at start (with or without space after)
    m = re.match(r'^(\d{2})[.\-/](\d{2})[.\-/](\d{2,4})', name)
    if m:
        d, mo, y = m.group(1), m.group(2), m.group(3)
        if len(y) == 2:
            y = "20" + y if int(y) < 50 else "19" + y
        try:
            dt = datetime.strptime(f"{d}/{mo}/{y}", "%d/%m/%Y")
            if 1990 <= dt.year <= 2030:
                return dt
        except ValueError:
            pass

    # Pattern: YYYY-MM-DD anywhere (screenshots, WhatsApp)
    m = re.search(r'(\d{4})[.\-](\d{2})[.\-](\d{2})', name)
    if m:
        y, mo, d = m.group(1), m.group(2), m.group(3)
        try:
            dt = datetime.strptime(f"{d}/{mo}/{y}", "%d/%m/%Y")
            if 1990 <= dt.year <= 2030:
                return dt
        except ValueError:
            pass

    # Pattern: YYMMDD at start (e.g., 140814 = 14/08/2014)
    m = re.match(r'^(\d{6})\b', name)
    if m:
        digits = m.group(1)
        y2, mo, d = digits[:2], digits[2:4], digits[4:6]
        y = "20" + y2 if int(y2) < 50 else "19" + y2
        try:
            dt = datetime.strptime(f"{d}/{mo}/{y}", "%d/%m/%Y")
            if 1990 <= dt.year <= 2030:
                return dt
        except ValueError:
            pass

    # Pattern: DD.MM.YY or DD.MM.YYYY anywhere in filename
    m = re.search(r'(\d{2})[.\-/](\d{2})[.\-/](\d{2,4})', name)
    if m:
        d, mo, y = m.group(1), m.group(2), m.group(3)
        if len(y) == 2:
            y = "20" + y if int(y) < 50 else "19" + y
        try:
            dt = datetime.strptime(f"{d}/{mo}/{y}", "%d/%m/%Y")
            if 1990 <= dt.year <= 2030:
                return dt
        except ValueError:
            pass

    return None


def extract_subject_from_filename(filename):
    """
    Extract a meaningful subject/title from the filename.
    Strips dates, extensions, and common prefixes.
    """
    name = os.path.splitext(filename)[0]

    # Remove leading date patterns
    name = re.sub(r'^\d{2}[.\-/]\d{2}[.\-/]\d{2,4}\s*', '', name)
    name = re.sub(r'^\d{6}\s*', '', name)

    # Remove Screenshot/WhatsApp prefixes with dates
    name = re.sub(r'^(Screenshot|WhatsApp Image)\s*\d{4}[.\-]\d{2}[.\-]\d{2}\s*(at\s*\d{2}[.\-]\d{2}[.\-]\d{2})?\s*', '', name, flags=re.IGNORECASE)

    # Remove "copy N" suffixes
    name = re.sub(r'\s*copy\s*\d*\s*$', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\s*\(\d+\)\s*$', '', name)
    name = re.sub(r'_\d+$', '', name)

    # Clean up
    name = name.strip(' .-_')

    return name if len(name) > 1 else "not available"


def extract_sender_from_filename(filename):
    """
    Extract sender/source from filename based on known patterns.
    Many files follow: 'DD.MM.YY Source Description.ext'
    """
    name = os.path.splitext(filename)[0]

    # Remove leading date patterns
    name_no_date = re.sub(r'^\d{2}[.\-/]\d{2}[.\-/]\d{2,4}\s*', '', name)
    name_no_date = re.sub(r'^\d{6}\s*', '', name_no_date)

    # Known sender patterns from filenames
    sender_patterns = [
        (r'^SwissMed\b', 'SwissMed'),
        (r'^MBP\b', 'MBP Avocats'),
        (r'^Marsens\b', 'Marsens / RFSM'),
        (r'^BCF\b', 'Banque Cantonale de Fribourg'),
        (r'^TC\b', 'Tribunal Cantonal'),
        (r'^MP\b', 'Ministère Public'),
        (r'^PP\b', 'Ministère Public (PP)'),
        (r'^pp\b', 'Ministère Public (PP)'),
        (r'^Arr[êe]t\s*TC\b', 'Tribunal Cantonal'),
        (r'^Citation\b', 'Tribunal'),
        (r'^Bordereau\b', 'Tribunal'),
        (r'^Salin\b', 'M. Salin'),
        (r'^M\.\s*Salin\b', 'M. Salin'),
        (r'^Prosecutor\b', 'Ministère Public'),
        (r'^Recours\b', 'Tribunal'),
        (r'^D[ée]p[ôo]t\b', 'Tribunal'),
        (r'^Loyer\b', 'Landlord / Bailleur'),
    ]

    for pattern, sender in sender_patterns:
        if re.match(pattern, name_no_date, re.IGNORECASE):
            return sender

    return None


def extract_sender_from_text(text):
    """
    Try to extract sender/recipient from document text content.
    Looks for common patterns in legal/medical documents.
    """
    if not text or len(text) < 10:
        return None, None

    sender = None
    recipient = None

    # Look for "From:" / "De:" patterns
    m = re.search(r'(?:From|De|Von)\s*:\s*(.+?)(?:\n|$)', text, re.IGNORECASE)
    if m:
        sender = m.group(1).strip()[:80]

    # Look for "To:" / "À:" patterns
    m = re.search(r'(?:To|À|An)\s*:\s*(.+?)(?:\n|$)', text, re.IGNORECASE)
    if m:
        recipient = m.group(1).strip()[:80]

    # Look for email addresses as sender indicator
    if not sender:
        emails = re.findall(r'[\w.+-]+@[\w-]+\.[\w.]+', text[:1000])
        if emails:
            sender = emails[0]

    return sender, recipient


def extract_metadata(filepath):
    """Extract metadata from any supported file type."""
    ext = os.path.splitext(filepath)[1].lower()
    basename = os.path.basename(filepath)

    if ext == ".eml":
        meta = extract_eml_metadata(filepath)
    elif ext == ".pdf":
        meta = extract_pdf_metadata(filepath)
    elif ext in (".doc", ".docx", ".odt", ".rtf"):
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

    # Fallback: extract date from filename if not found
    if meta.get("date") is None or meta.get("date_str") == "not available":
        fn_date = extract_date_from_filename(basename)
        if fn_date:
            meta["date"] = fn_date
            meta["date_str"] = fn_date.strftime("%d/%m/%Y")

    # Fallback: extract sender from filename if not found
    if not meta.get("sender") or meta.get("sender") == "not available":
        fn_sender = extract_sender_from_filename(basename)
        if fn_sender:
            meta["sender"] = fn_sender

    # Fallback: extract sender/recipient from PDF/DOC text content
    if ext == ".pdf" and (
        meta.get("sender") == "not available" or meta.get("recipient") == "not available"
    ):
        try:
            import fitz
            real_path = os.path.realpath(filepath)
            if os.path.getsize(real_path) < 100 * 1024 * 1024:  # < 100 MB
                doc = fitz.open(real_path)
                text = doc[0].get_text("text")[:2000] if len(doc) > 0 else ""
                doc.close()
                text_sender, text_recipient = extract_sender_from_text(text)
                if text_sender and meta.get("sender") == "not available":
                    meta["sender"] = text_sender
                if text_recipient and meta.get("recipient") == "not available":
                    meta["recipient"] = text_recipient
        except Exception:
            pass

    # Fallback: extract subject from filename if not found
    if not meta.get("subject") or meta.get("subject") == "not available":
        fn_subject = extract_subject_from_filename(basename)
        if fn_subject and fn_subject != "not available":
            meta["subject"] = fn_subject

    meta["filename"] = basename
    return meta
