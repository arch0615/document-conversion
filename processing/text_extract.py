"""Extract full text from all document PDFs with P-number and page references."""

import os
import subprocess
import fitz  # PyMuPDF

# Skip text extraction for files larger than this (avoids memory/time issues)
MAX_EXTRACT_SIZE = 100 * 1024 * 1024  # 100 MB


def extract_text_from_pdf(pdf_path):
    """Extract text from a PDF. Falls back to OCR if no text found."""
    real_path = os.path.realpath(pdf_path)

    # Skip huge files
    if os.path.getsize(real_path) > MAX_EXTRACT_SIZE:
        return ["[File too large for text extraction]"]

    try:
        doc = fitz.open(real_path)
    except Exception:
        return ["[Could not open file]"]

    pages_text = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        text = page.get_text("text").strip()

        # If no text extracted, try OCR via tesseract
        if not text or len(text) < 10:
            text = ocr_page(real_path, page_num)

        if not text:
            text = "[not readable]"

        pages_text.append(text)

    doc.close()
    return pages_text


def ocr_page(pdf_path, page_num):
    """OCR a single page using tesseract via pdf2image."""
    try:
        from pdf2image import convert_from_path
        import tempfile

        images = convert_from_path(
            pdf_path,
            first_page=page_num + 1,
            last_page=page_num + 1,
            dpi=200,
            timeout=60
        )

        if not images:
            return ""

        # Save temp image and OCR it
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            images[0].save(tmp.name, "PNG")
            tmp_path = tmp.name

        try:
            result = subprocess.run(
                ["tesseract", tmp_path, "stdout",
                 "-l", "eng+fra+deu",
                 "--psm", "6"],
                capture_output=True, text=True, timeout=30
            )
            return result.stdout.strip()
        finally:
            os.remove(tmp_path)

    except Exception:
        return ""


def create_text_extraction_file(documents, output_path, progress_callback=None,
                                use_original=False):
    """
    Create a text extraction file containing all extracted text
    organized by P-number and page reference.

    If use_original=True, extracts from the original PDF (before overlay)
    to avoid garbled text from Form XObjects or rasterized pages.
    """
    total = len(documents)
    lines = []
    lines.append("FULL TEXT EXTRACTION")
    lines.append("=" * 60)
    lines.append("")

    for idx, doc_meta in enumerate(documents):
        if progress_callback:
            progress_callback(idx + 1, total, doc_meta.get("filename", ""))

        if use_original and doc_meta.get("original_pdf_path"):
            pdf_path = doc_meta.get("original_pdf_path")
        else:
            pdf_path = doc_meta.get("pdf_path")
        p_number = doc_meta.get("p_number", "")
        filename = doc_meta.get("filename", "")
        date_str = doc_meta.get("date_str", "not available")
        page_start = doc_meta.get("page_start", 0)
        page_range = doc_meta.get("page_range", "")

        lines.append("=" * 60)
        lines.append(f"{p_number} | {filename} | Date: {date_str}")
        lines.append(f"{page_range} in Master PDF")
        lines.append("=" * 60)
        lines.append("")

        if not pdf_path or not os.path.exists(os.path.realpath(pdf_path)):
            lines.append("[File not available for text extraction]")
            lines.append("")
            continue

        pages_text = extract_text_from_pdf(pdf_path)

        for i, text in enumerate(pages_text):
            master_page = page_start + i
            lines.append(f"--- Page {i + 1} (Master PDF page {master_page}) ---")
            lines.append(text)
            lines.append("")

        lines.append("")

    lines.append("=" * 60)
    lines.append("END OF TEXT EXTRACTION")
    lines.append("=" * 60)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    return output_path
