"""
Split a multi-page scanned PDF into individual documents using Claude Vision.
Identifies document boundaries, dates, senders, recipients, and language.
"""

import os
import json
import base64
import fitz
import anthropic


def analyze_pdf_pages(pdf_path, api_key, progress_callback=None):
    """
    Analyze every page of a PDF using Claude Vision to identify:
    - Document boundaries (FIRST page vs CONTINUATION)
    - Date, sender/source, recipient, subject, language

    Returns list of document groups: [{pages: [0,1,2], date, sender, recipient, subject, language}, ...]
    """
    client = anthropic.Anthropic(api_key=api_key)
    doc = fitz.open(pdf_path)
    total = len(doc)

    print(f"Analyzing {total} pages with Claude Vision...")

    page_info = []

    for pg in range(total):
        if progress_callback:
            progress_callback("Analyzing pages", pg + 1, total, os.path.basename(pdf_path))

        page = doc[pg]
        pix = page.get_pixmap(dpi=100)
        img_bytes = pix.tobytes("png")
        img_b64 = base64.b64encode(img_bytes).decode()

        try:
            r = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=300,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_b64}},
                        {"type": "text", "text": (
                            "Analyze this scanned medical/legal document page. "
                            "Return ONLY valid JSON:\n"
                            "{\n"
                            '  "is_first_page": true or false (is this the FIRST page of a new document, or continuation of previous?),\n'
                            '  "date": "DD/MM/YYYY or not available",\n'
                            '  "sender": "hospital, clinic, doctor, or organization name",\n'
                            '  "recipient": "who it was sent to, or not available",\n'
                            '  "subject": "brief description of document type and content (max 60 chars)",\n'
                            '  "language": "FR or EN or DE"\n'
                            "}"
                        )}
                    ]
                }]
            )

            rt = r.content[0].text.strip()
            if "{" in rt:
                data = json.loads(rt[rt.index("{"):rt.rindex("}") + 1])
                page_info.append(data)
                if (pg + 1) % 20 == 0:
                    print(f"  Page {pg+1}/{total}: {data.get('subject', '?')[:50]}")
            else:
                page_info.append({"is_first_page": False})

        except Exception as e:
            page_info.append({"is_first_page": False})
            if "rate" in str(e).lower():
                import time
                time.sleep(5)

    doc.close()

    # Group pages into documents
    documents = []
    current_doc = None

    for pg, info in enumerate(page_info):
        if info.get("is_first_page", False) or current_doc is None:
            # Start a new document
            if current_doc is not None:
                documents.append(current_doc)
            current_doc = {
                "pages": [pg],
                "date": info.get("date", "not available"),
                "sender": info.get("sender", "not available"),
                "recipient": info.get("recipient", "not available"),
                "subject": info.get("subject", "not available"),
                "language": info.get("language", "FR"),
            }
        else:
            # Continuation of current document
            current_doc["pages"].append(pg)

    if current_doc is not None:
        documents.append(current_doc)

    print(f"\nFound {len(documents)} documents in {total} pages")
    return documents


def split_pdf_by_documents(pdf_path, documents, output_dir, base_name="SwissMed"):
    """
    Split a PDF into individual document PDFs based on page groupings.
    Returns list of output file paths with metadata.
    """
    doc = fitz.open(pdf_path)
    output_files = []

    os.makedirs(output_dir, exist_ok=True)

    for i, doc_info in enumerate(documents):
        pages = doc_info["pages"]
        date_str = doc_info.get("date", "not available")

        # Build filename
        date_prefix = date_str.replace("/", ".") if date_str != "not available" else "undated"
        subject = doc_info.get("subject", "page").replace("/", "-").replace("\\", "-")[:40]
        out_name = f"{date_prefix} {base_name} {subject}.pdf"
        out_path = os.path.join(output_dir, out_name)

        # Extract pages
        new_doc = fitz.open()
        for pg in pages:
            new_doc.insert_pdf(doc, from_page=pg, to_page=pg)

        new_doc.save(out_path)
        new_doc.close()

        output_files.append({
            "path": out_path,
            "filename": out_name,
            "pages": len(pages),
            **doc_info,
        })

    doc.close()
    return output_files
