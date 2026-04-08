"""Add metadata header overlay directly onto the first page of each document PDF.

Stamps the header on top of the existing page content (no Form XObject wrapping,
no page height changes) so that pages survive insert_pdf merging intact.
"""

import os
import shutil

import fitz  # PyMuPDF

MAX_OVERLAY_SIZE = 500 * 1024 * 1024  # 500 MB — raised since direct stamp is lightweight


def add_metadata_overlay(pdf_path, doc_meta, output_path):
    """
    Stamp a metadata header block directly on top of the first page of a PDF.
    Draws an opaque background over the top margin, then renders metadata text.
    No page resizing — original page dimensions are preserved.
    """
    real_path = os.path.realpath(pdf_path)
    file_size = os.path.getsize(real_path)
    if file_size > MAX_OVERLAY_SIZE:
        if os.path.exists(output_path):
            os.remove(output_path)
        os.symlink(real_path, output_path)
        return output_path

    doc = fitz.open(real_path)
    if len(doc) == 0:
        doc.close()
        shutil.copy2(real_path, output_path)
        return output_path

    p_number = doc_meta.get("p_number", "")
    date_str = doc_meta.get("date_str", "not available")
    sender = doc_meta.get("sender", "not available")
    recipient = doc_meta.get("recipient", "not available")
    subject = doc_meta.get("subject", "not available")
    language = doc_meta.get("language", "")

    def trunc(s, maxlen=80):
        if not s:
            return "not available"
        return s[:maxlen] + "..." if len(s) > maxlen else s

    HEADER_HEIGHT = 72  # points (~1 inch / 2.54 cm) — fits in most top margins

    first_page = doc[0]

    # Normalize rotation so we draw on the visible page correctly
    rotation = first_page.rotation
    if rotation != 0:
        first_page.set_rotation(0)

    page_width = first_page.rect.width

    # Draw opaque header background over the top of the page
    header_rect = fitz.Rect(0, 0, page_width, HEADER_HEIGHT)
    first_page.draw_rect(
        header_rect,
        color=(0.70, 0.76, 0.86),
        fill=(0.93, 0.95, 0.98),
        width=0.5,
        overlay=True,
    )

    # Bottom border line
    first_page.draw_line(
        fitz.Point(0, HEADER_HEIGHT - 0.5),
        fitz.Point(page_width, HEADER_HEIGHT - 0.5),
        color=(0.60, 0.68, 0.80),
        width=1.5,
        overlay=True,
    )

    # P-number (large, bold, dark blue)
    first_page.insert_text(
        fitz.Point(10, 18),
        p_number,
        fontsize=13,
        fontname="helv",
        color=(0.10, 0.22, 0.58),
        overlay=True,
    )

    # Date and language on the right
    right_text = f"Date: {date_str}"
    if language:
        right_text += f"  [{language}]"
    right_w = fitz.get_text_length(right_text, fontname="helv", fontsize=8)
    first_page.insert_text(
        fitz.Point(page_width - right_w - 10, 16),
        right_text,
        fontsize=8,
        fontname="helv",
        color=(0.35, 0.40, 0.50),
        overlay=True,
    )

    # From / To / Subject rows
    y = 32
    for label, value in [
        ("From:", trunc(sender)),
        ("To:", trunc(recipient)),
        ("Subject:", trunc(subject)),
    ]:
        first_page.insert_text(
            fitz.Point(10, y),
            label,
            fontsize=8,
            fontname="helv",
            color=(0.35, 0.40, 0.50),
            overlay=True,
        )
        first_page.insert_text(
            fitz.Point(58, y),
            value,
            fontsize=8,
            fontname="helv",
            color=(0.10, 0.10, 0.15),
            overlay=True,
        )
        y += 14

    # Restore rotation if it was changed
    if rotation != 0:
        first_page.set_rotation(rotation)

    doc.save(output_path)
    doc.close()

    return output_path
