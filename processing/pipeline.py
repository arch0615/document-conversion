"""Main processing pipeline: orchestrates all steps."""

import os
import shutil
from datetime import datetime

import fitz  # PyMuPDF

from .metadata import extract_metadata
from .converter import convert_to_pdf, remove_blank_pages
from .dedup import find_duplicates
from .overlay import add_metadata_overlay
from .master_pdf import create_master_pdf
from .index_file import create_index_excel
from .text_extract import create_text_extraction_file


def process_files(upload_dir, output_dir, progress_callback=None):
    """
    Full processing pipeline with progress reporting.
    Returns (documents list, duplicates list, output_files dict).
    """
    def report(step, current, total, filename=""):
        if progress_callback:
            progress_callback(step, current, total, filename)

    # Clean output dir
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    temp_pdf_dir = os.path.join(output_dir, "temp_pdfs")
    final_pdf_dir = os.path.join(output_dir, "final_pdfs")
    os.makedirs(temp_pdf_dir, exist_ok=True)
    os.makedirs(final_pdf_dir, exist_ok=True)

    # 1. Gather all files
    all_files = []
    for fname in os.listdir(upload_dir):
        fpath = os.path.join(upload_dir, fname)
        if os.path.isfile(fpath):
            all_files.append(fpath)

    total_files = len(all_files)
    if not all_files:
        return [], [], {}

    # 2. Remove duplicates
    report("Removing duplicates", 0, total_files)
    unique_files, duplicates = find_duplicates(all_files)
    report("Removing duplicates", total_files, total_files)

    # 3 & 4. Extract metadata and convert to PDF
    documents = []
    failed_files = []
    unique_count = len(unique_files)
    for idx, filepath in enumerate(unique_files):
        fname = os.path.basename(filepath)
        report("Converting files", idx + 1, unique_count, fname)

        # Skip zero-byte files
        try:
            if os.path.getsize(filepath) == 0:
                failed_files.append({"filename": fname, "reason": "Empty file (0 bytes)"})
                continue
        except OSError:
            failed_files.append({"filename": fname, "reason": "Cannot read file"})
            continue

        # Extract metadata (with fallback)
        try:
            meta = extract_metadata(filepath)
        except Exception as e:
            meta = {
                "date": None, "date_str": "not available",
                "sender": "not available", "recipient": "not available",
                "subject": "not available", "attachments": [],
                "type": os.path.splitext(fname)[1].lstrip("."),
                "filename": fname,
            }

        # Convert to PDF (with error handling)
        try:
            pdf_path = convert_to_pdf(filepath, temp_pdf_dir)
        except Exception as e:
            failed_files.append({"filename": fname, "reason": f"Conversion failed: {str(e)}"})
            continue

        if not pdf_path or not os.path.exists(pdf_path):
            failed_files.append({"filename": fname, "reason": "Conversion produced no output"})
            continue

        # Remove blank pages
        try:
            remove_blank_pages(pdf_path)
        except Exception:
            pass

        # Validate the PDF is readable
        try:
            doc = fitz.open(pdf_path)
            page_count = len(doc)
            if page_count == 0:
                doc.close()
                failed_files.append({"filename": fname, "reason": "Converted PDF has 0 pages"})
                continue
            doc.close()
        except Exception as e:
            failed_files.append({"filename": fname, "reason": f"Corrupt PDF: {str(e)}"})
            continue

        meta["pdf_path"] = pdf_path
        meta["page_count"] = page_count
        meta["original_path"] = filepath
        documents.append(meta)

    # 5. Sort by date
    report("Sorting by date", 0, 1)
    for doc in documents:
        if doc["date"] is not None and doc["date"].tzinfo is not None:
            doc["date"] = doc["date"].replace(tzinfo=None)

    def sort_key(doc):
        if doc["date"] is None:
            return datetime.max
        return doc["date"]

    documents.sort(key=sort_key)

    # 6. Assign P-numbers
    for i, doc in enumerate(documents):
        doc["p_number"] = f"P{i + 1:04d}"

    report("Sorting by date", 1, 1)

    # 7. Add metadata overlay
    doc_count = len(documents)
    for idx, doc in enumerate(documents):
        report("Adding metadata overlays", idx + 1, doc_count, doc["filename"])

        pdf_path = doc["pdf_path"]
        basename = os.path.basename(pdf_path)
        overlay_path = os.path.join(final_pdf_dir, f"{doc['p_number']}_{basename}")

        try:
            add_metadata_overlay(pdf_path, doc, overlay_path)
            doc["pdf_path"] = overlay_path
        except Exception as e:
            # If overlay fails, use the original PDF without overlay
            print(f"Overlay FAILED for {doc['filename']}: {e}")
            import shutil as _shutil
            _shutil.copy2(pdf_path, overlay_path)
            doc["pdf_path"] = overlay_path

        try:
            d = fitz.open(doc["pdf_path"])
            doc["page_count"] = len(d)
            d.close()
        except Exception:
            pass

    # 8. Recalculate page ranges
    current_page = 1
    for doc in documents:
        start_page = current_page
        end_page = current_page + doc["page_count"] - 1
        doc["page_start"] = start_page
        doc["page_end"] = end_page
        if start_page == end_page:
            doc["page_range"] = f"page {start_page}"
        else:
            doc["page_range"] = f"pages {start_page}-{end_page}"
        current_page = end_page + 1

    # 9. Create output files
    output_files = {}

    report("Creating Master PDF", 0, 3)
    master_pdf_path = os.path.join(output_dir, "Master_Bundle.pdf")
    create_master_pdf(documents, master_pdf_path)
    output_files["master_pdf"] = master_pdf_path

    report("Creating Index file", 1, 3)
    index_path = os.path.join(output_dir, "P_Number_Index.xlsx")
    create_index_excel(documents, index_path)
    output_files["index"] = index_path

    report("Extracting text", 2, 3)
    text_path = os.path.join(output_dir, "Text_Extraction.txt")
    create_text_extraction_file(documents, text_path)
    output_files["text"] = text_path

    report("Complete", 3, 3)

    return documents, duplicates, output_files, failed_files


def generate_outputs(output_dir, progress_callback=None):
    """
    Regenerate the 3 output files (Master PDF, Index Excel, Text Extraction)
    from existing processed data in final_pdfs/ and _state.json.
    """
    import json

    def report(step, current, total, filename=""):
        if progress_callback:
            progress_callback(step, current, total, filename)

    state_file = os.path.join(output_dir, "_state.json")
    final_pdf_dir = os.path.join(output_dir, "final_pdfs")

    if not os.path.exists(state_file):
        raise FileNotFoundError("No processing results found. Process files first.")

    with open(state_file) as f:
        state = json.load(f)

    if not state.get("documents"):
        raise ValueError("No documents in results. Process files first.")

    # Rebuild documents list with pdf_path references
    documents = []
    for doc in state["documents"]:
        # Find the matching PDF in final_pdfs/
        p_num = doc["p_number"]
        pdf_file = None
        for fname in os.listdir(final_pdf_dir):
            if fname.startswith(p_num + "_"):
                pdf_file = os.path.join(final_pdf_dir, fname)
                break

        if not pdf_file or not os.path.exists(pdf_file):
            continue

        # Read page count from actual PDF
        try:
            d = fitz.open(pdf_file)
            page_count = len(d)
            d.close()
        except Exception:
            page_count = doc.get("page_count", 0)

        documents.append({
            "p_number": doc["p_number"],
            "filename": doc["filename"],
            "date_str": doc["date"],
            "sender": doc["sender"],
            "recipient": doc["recipient"],
            "subject": doc["subject"],
            "type": doc.get("type", ""),
            "page_count": page_count,
            "attachments": doc.get("attachments", []),
            "pdf_path": pdf_file,
        })

    # Recalculate page ranges
    current_page = 1
    for doc in documents:
        start_page = current_page
        end_page = current_page + doc["page_count"] - 1
        doc["page_start"] = start_page
        doc["page_end"] = end_page
        if start_page == end_page:
            doc["page_range"] = f"page {start_page}"
        else:
            doc["page_range"] = f"pages {start_page}-{end_page}"
        current_page = end_page + 1

    # Generate output files
    output_files = {}

    report("Creating Master PDF", 0, 3)
    master_pdf_path = os.path.join(output_dir, "Master_Bundle.pdf")
    create_master_pdf(documents, master_pdf_path)
    output_files["master_pdf"] = master_pdf_path

    report("Creating Index file", 1, 3)
    index_path = os.path.join(output_dir, "P_Number_Index.xlsx")
    create_index_excel(documents, index_path)
    output_files["index"] = index_path

    report("Extracting text", 2, 3)
    text_path = os.path.join(output_dir, "Text_Extraction.txt")
    create_text_extraction_file(documents, text_path)
    output_files["text"] = text_path

    report("Complete", 3, 3)

    # Update state with new download info and page ranges
    for i, doc in enumerate(documents):
        if i < len(state["documents"]):
            state["documents"][i]["page_range"] = doc["page_range"]
            state["documents"][i]["page_count"] = doc["page_count"]

    available_downloads = {}
    for key, path in output_files.items():
        if os.path.exists(path):
            available_downloads[key] = {
                "filename": os.path.basename(path),
                "size": os.path.getsize(path),
            }
    state["downloads"] = available_downloads

    with open(state_file, "w") as f:
        json.dump(state, f)

    return output_files
