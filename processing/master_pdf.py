"""Create the master PDF by merging all document PDFs in order."""

import fitz  # PyMuPDF


def create_master_pdf(documents, output_path):
    """
    Merge all document PDFs into a single master PDF.
    Documents must already be sorted and have 'pdf_path' set.
    Returns the total page count.
    """
    master = fitz.open()

    for doc_meta in documents:
        pdf_path = doc_meta.get("pdf_path")
        if not pdf_path:
            continue
        try:
            src = fitz.open(pdf_path)
            master.insert_pdf(src)
            src.close()
        except Exception as e:
            print(f"Warning: Could not add {pdf_path}: {e}")

    if len(master) > 0:
        master.save(output_path)

    total_pages = len(master)
    master.close()
    return total_pages
