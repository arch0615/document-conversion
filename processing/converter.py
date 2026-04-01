"""Convert various file types to PDF."""

import email
import email.header
import os
import subprocess
import tempfile

import fitz  # PyMuPDF


# ─── A4 constants ───
A4_WIDTH = 595
A4_HEIGHT = 842
MARGIN_LEFT = 50
MARGIN_RIGHT = 50
MARGIN_TOP = 50
MARGIN_BOTTOM = 50
TEXT_WIDTH = A4_WIDTH - MARGIN_LEFT - MARGIN_RIGHT
TEXT_HEIGHT = A4_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM
FONT_SIZE = 10
FONT_NAME = "helv"
LINE_HEIGHT = FONT_SIZE * 1.4


def decode_header_value(value):
    if value is None:
        return ""
    decoded_parts = email.header.decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            result.append(part)
    return " ".join(result).strip()


def wrap_text(text, max_chars_per_line):
    """Word-wrap text to fit within max_chars_per_line."""
    result = []
    for line in text.split("\n"):
        if not line:
            result.append("")
            continue
        while len(line) > max_chars_per_line:
            # Find last space before limit
            split_at = line.rfind(" ", 0, max_chars_per_line)
            if split_at <= 0:
                split_at = max_chars_per_line
            result.append(line[:split_at])
            line = line[split_at:].lstrip()
        result.append(line)
    return result


def text_to_pdf_pages(doc, text, fontsize=FONT_SIZE, fontname=FONT_NAME):
    """
    Write text across multiple A4 pages using insert_text line by line.
    No blank pages — every page has content.
    """
    line_h = fontsize * 1.4
    max_lines_per_page = int(TEXT_HEIGHT / line_h)
    chars_per_line = int(TEXT_WIDTH / (fontsize * 0.52))

    # Wrap all text into lines that fit the page width
    wrapped_lines = wrap_text(text, chars_per_line)

    # Split into page-sized chunks
    for page_start in range(0, len(wrapped_lines), max_lines_per_page):
        page_lines = wrapped_lines[page_start:page_start + max_lines_per_page]

        page = doc.new_page(width=A4_WIDTH, height=A4_HEIGHT)
        y = MARGIN_TOP + fontsize

        for line in page_lines:
            if line and line.strip():
                try:
                    page.insert_text(
                        fitz.Point(MARGIN_LEFT, y),
                        line,
                        fontsize=fontsize, fontname=fontname,
                        color=(0.1, 0.1, 0.1)
                    )
                except Exception:
                    pass
            y += line_h


def eml_to_pdf(filepath, output_dir):
    """Convert an .eml file to PDF, including attachments."""
    with open(filepath, "rb") as f:
        msg = email.message_from_bytes(f.read())

    basename = os.path.splitext(os.path.basename(filepath))[0]
    pdf_paths = []

    # Build email body text
    sender = decode_header_value(msg.get("From", ""))
    recipient = decode_header_value(msg.get("To", ""))
    subject = decode_header_value(msg.get("Subject", ""))
    date = decode_header_value(msg.get("Date", ""))

    body_text = ""
    html_body = ""

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disposition = str(part.get("Content-Disposition", ""))
            if ctype == "text/plain" and "attachment" not in disposition:
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    body_text += payload.decode(charset, errors="replace")
            elif ctype == "text/html" and "attachment" not in disposition:
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    html_body += payload.decode(charset, errors="replace")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            body_text = payload.decode(charset, errors="replace")

    # Prefer plain text; fall back to noting HTML exists
    display_body = body_text.strip() if body_text.strip() else "(HTML content - see original)"

    # Build email content
    content = f"From: {sender}\nTo: {recipient}\nDate: {date}\nSubject: {subject}\n\n{display_body}"

    # Create email body PDF with proper multi-page handling
    email_pdf_path = os.path.join(output_dir, f"{basename}_email.pdf")
    doc = fitz.open()
    text_to_pdf_pages(doc, content)
    doc.save(email_pdf_path)
    doc.close()
    pdf_paths.append(email_pdf_path)

    # Extract and convert attachments
    if msg.is_multipart():
        att_index = 0
        for part in msg.walk():
            content_disposition = str(part.get("Content-Disposition", ""))
            ctype = part.get_content_type()

            is_attachment = "attachment" in content_disposition
            is_inline_file = (
                ctype not in ("text/plain", "text/html", "multipart/mixed",
                              "multipart/alternative", "multipart/related")
                and part.get_filename()
            )

            if is_attachment or is_inline_file:
                att_filename = part.get_filename()
                if not att_filename:
                    continue
                att_filename = decode_header_value(att_filename)
                payload = part.get_payload(decode=True)
                if not payload:
                    continue

                att_index += 1
                att_ext = os.path.splitext(att_filename)[1].lower()
                att_temp = os.path.join(output_dir, f"{basename}_att{att_index}{att_ext}")

                with open(att_temp, "wb") as af:
                    af.write(payload)

                # Convert attachment to PDF
                att_pdf = convert_to_pdf(att_temp, output_dir)
                if att_pdf:
                    pdf_paths.append(att_pdf)

                # Clean up temp attachment
                if os.path.exists(att_temp) and att_temp != att_pdf:
                    try:
                        os.remove(att_temp)
                    except OSError:
                        pass

    # Merge all PDFs (email body + attachments) into one
    if len(pdf_paths) == 1:
        final_path = os.path.join(output_dir, f"{basename}.pdf")
        os.rename(pdf_paths[0], final_path)
        return final_path

    merged = fitz.open()
    for p in pdf_paths:
        try:
            src = fitz.open(p)
            merged.insert_pdf(src)
            src.close()
        except Exception:
            pass

    final_path = os.path.join(output_dir, f"{basename}.pdf")
    merged.save(final_path)
    merged.close()

    # Clean up intermediates
    for p in pdf_paths:
        try:
            os.remove(p)
        except OSError:
            pass

    return final_path


def doc_to_pdf(filepath, output_dir):
    """Convert .doc/.docx to PDF using LibreOffice."""
    try:
        subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pdf",
             "--outdir", output_dir, filepath],
            capture_output=True, timeout=60
        )
        basename = os.path.splitext(os.path.basename(filepath))[0]
        pdf_path = os.path.join(output_dir, f"{basename}.pdf")
        if os.path.exists(pdf_path):
            return pdf_path
    except Exception:
        pass
    return None


def image_to_pdf(filepath, output_dir):
    """Convert an image file to PDF."""
    basename = os.path.splitext(os.path.basename(filepath))[0]
    pdf_path = os.path.join(output_dir, f"{basename}.pdf")

    try:
        doc = fitz.open()
        img = fitz.open(filepath)
        rect = img[0].rect
        page = doc.new_page(width=rect.width, height=rect.height)
        page.insert_image(rect, filename=filepath)
        img.close()
        doc.save(pdf_path)
        doc.close()
        return pdf_path
    except Exception:
        pass

    return None


def eml_nested_to_pdf(filepath, output_dir):
    """Convert a nested .eml attachment to PDF."""
    return eml_to_pdf(filepath, output_dir)


def remove_blank_pages(pdf_path):
    """Remove blank pages from a PDF. Modifies in place."""
    doc = fitz.open(pdf_path)
    blank_indices = []

    for i in range(len(doc)):
        page = doc[i]
        text = page.get_text().strip()
        images = page.get_images()
        drawings = page.get_drawings()

        if len(text) < 3 and len(images) == 0 and len(drawings) < 3:
            blank_indices.append(i)

    # Don't remove ALL pages — keep at least one
    if len(blank_indices) >= len(doc):
        doc.close()
        return

    # Delete in reverse order to preserve indices
    for i in reversed(blank_indices):
        doc.delete_page(i)

    if blank_indices:
        doc.save(pdf_path, incremental=False, deflate=True)

    doc.close()


def convert_to_pdf(filepath, output_dir):
    """Convert any supported file to PDF. Returns path to the PDF."""
    ext = os.path.splitext(filepath)[1].lower()

    if ext == ".pdf":
        basename = os.path.basename(filepath)
        dest = os.path.join(output_dir, basename)
        if os.path.abspath(filepath) != os.path.abspath(dest):
            import shutil
            shutil.copy2(filepath, dest)
            return dest
        return filepath

    if ext == ".eml":
        return eml_to_pdf(filepath, output_dir)

    if ext in (".doc", ".docx"):
        return doc_to_pdf(filepath, output_dir)

    if ext in (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif"):
        return image_to_pdf(filepath, output_dir)

    # Try LibreOffice as fallback
    return doc_to_pdf(filepath, output_dir)
