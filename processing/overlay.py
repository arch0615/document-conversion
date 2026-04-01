"""Add metadata header overlay to the first page of each document PDF."""

import fitz  # PyMuPDF


def add_metadata_overlay(pdf_path, doc_meta, output_path):
    """
    Stamp a metadata header block at the top of the first page of a PDF.
    Shifts existing content down to make room.
    Handles rotated/scanned pages by rasterizing with correct orientation.
    """
    doc = fitz.open(pdf_path)
    if len(doc) == 0:
        doc.close()
        return pdf_path

    p_number = doc_meta.get("p_number", "")
    date_str = doc_meta.get("date_str", "not available")
    sender = doc_meta.get("sender", "not available")
    recipient = doc_meta.get("recipient", "not available")
    subject = doc_meta.get("subject", "not available")

    def trunc(s, maxlen=80):
        if not s:
            return "not available"
        return s[:maxlen] + "..." if len(s) > maxlen else s

    HEADER_HEIGHT = 95
    RENDER_DPI = 200

    first_page = doc[0]
    rotation = first_page.rotation
    mediabox = first_page.mediabox
    is_landscape_scan = mediabox.width > mediabox.height and rotation != 0

    if rotation != 0:
        # For rotated pages: render the raw content without PDF rotation,
        # then apply the correct rotation to make it readable.
        # Common scanner pattern: landscape mediabox + rotation=90
        # means content was scanned upside-down and needs 180 rotation.
        first_page.set_rotation(0)
        pix = first_page.get_pixmap(dpi=RENDER_DPI)

        if is_landscape_scan:
            # Landscape scan with rotation — content is typically upside-down
            # Rotate 180 to make it readable in landscape
            from PIL import Image
            import io
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            img = img.rotate(180, expand=False)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            img_bytes = buf.getvalue()

            page_width = pix.width * 72.0 / RENDER_DPI
            page_height = pix.height * 72.0 / RENDER_DPI
        else:
            # Portrait with rotation — use get_pixmap with rotation applied
            first_page.set_rotation(rotation)
            pix = first_page.get_pixmap(dpi=RENDER_DPI)
            img_bytes = pix.tobytes("png")
            page_width = pix.width * 72.0 / RENDER_DPI
            page_height = pix.height * 72.0 / RENDER_DPI

        new_width = page_width
        new_height = page_height + HEADER_HEIGHT

        new_doc = fitz.open()
        new_page = new_doc.new_page(width=new_width, height=new_height)

        img_rect = fitz.Rect(0, HEADER_HEIGHT, new_width, new_height)
        new_page.insert_image(img_rect, stream=img_bytes)
    else:
        # Non-rotated: use show_pdf_page (preserves vector/text quality)
        page_width = first_page.rect.width
        page_height = first_page.rect.height

        new_width = page_width
        new_height = page_height + HEADER_HEIGHT

        new_doc = fitz.open()
        new_page = new_doc.new_page(width=new_width, height=new_height)

        target_rect = fitz.Rect(0, HEADER_HEIGHT, new_width, new_height)
        new_page.show_pdf_page(target_rect, doc, 0)

    # Draw header background ON TOP
    header_rect = fitz.Rect(0, 0, new_width, HEADER_HEIGHT)
    new_page.draw_rect(header_rect, color=(0.70, 0.76, 0.86), fill=(0.93, 0.95, 0.98), width=0.5)

    new_page.draw_line(
        fitz.Point(0, HEADER_HEIGHT - 0.5),
        fitz.Point(new_width, HEADER_HEIGHT - 0.5),
        color=(0.60, 0.68, 0.80), width=1.5
    )

    # Insert metadata text
    new_page.insert_text(
        fitz.Point(14, 22), p_number,
        fontsize=15, fontname="helv", color=(0.10, 0.22, 0.58)
    )

    date_text = f"Date: {date_str}"
    date_w = fitz.get_text_length(date_text, fontname="helv", fontsize=9)
    new_page.insert_text(
        fitz.Point(new_width - date_w - 14, 20), date_text,
        fontsize=9, fontname="helv", color=(0.35, 0.40, 0.50)
    )

    y = 40
    for label, value in [
        ("From:", trunc(sender)),
        ("To:", trunc(recipient)),
        ("Subject:", trunc(subject)),
    ]:
        new_page.insert_text(
            fitz.Point(14, y), label,
            fontsize=9, fontname="helv", color=(0.35, 0.40, 0.50)
        )
        new_page.insert_text(
            fitz.Point(70, y), value,
            fontsize=9, fontname="helv", color=(0.10, 0.10, 0.15)
        )
        y += 16

    # Copy remaining pages as-is
    if len(doc) > 1:
        new_doc.insert_pdf(doc, from_page=1)

    new_doc.save(output_path)
    new_doc.close()
    doc.close()

    return output_path
