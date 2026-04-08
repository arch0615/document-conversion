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
from .ai_extract import extract_metadata_with_ai, ocr_page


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
    def dedup_progress(current, total, filename):
        report("Removing duplicates", current, total, filename)

    unique_files, duplicates = find_duplicates(all_files, progress_callback=dedup_progress)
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

        # Remove blank pages (skip for large files to avoid memory issues)
        real_pdf = os.path.realpath(pdf_path)
        try:
            if os.path.getsize(real_pdf) < 100 * 1024 * 1024:  # < 500 MB
                remove_blank_pages(real_pdf)
        except Exception:
            pass

        # Validate the PDF is readable
        try:
            doc = fitz.open(real_pdf)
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

    # 5. AI metadata extraction for documents missing sender/recipient
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key:
        missing = [d for d in documents if
                   d.get("sender") == "not available" or
                   d.get("recipient") == "not available"]
        if missing:
            for idx, doc in enumerate(missing):
                report("AI metadata extraction", idx + 1, len(missing), doc["filename"])

                # Get text from first page (or use filename for large files)
                pdf_path = doc.get("pdf_path", "")
                text = ""
                if pdf_path:
                    text = ocr_page(pdf_path, page_num=0)

                if not text or len(text.strip()) < 10:
                    text = f"(No text extracted. Filename only: {doc['filename']})"

                result = extract_metadata_with_ai(text, doc["filename"], api_key)
                if result:
                    for field in ["sender", "recipient", "subject"]:
                        val = result.get(field, "not available")
                        if val and val != "not available":
                            if doc.get(field) == "not available":
                                doc[field] = val
                    # Update date if AI found one and we don't have one
                    if result.get("language"):
                        doc["language"] = result["language"].upper()[:2]
                    ai_date = result.get("date", "not available")
                    if ai_date and ai_date != "not available" and doc.get("date_str") == "not available":
                        doc["date_str"] = ai_date

    # 6. Sort by date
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
    overlay_warnings = []
    for idx, doc in enumerate(documents):
        report("Adding metadata overlays", idx + 1, doc_count, doc["filename"])

        pdf_path = doc["pdf_path"]
        # Keep original path for text extraction (avoids garbled XObject text)
        doc["original_pdf_path"] = pdf_path
        basename = os.path.basename(pdf_path)
        overlay_path = os.path.join(final_pdf_dir, f"{doc['p_number']}_{basename}")

        try:
            add_metadata_overlay(pdf_path, doc, overlay_path)
            doc["pdf_path"] = overlay_path
        except Exception as e:
            # If overlay fails, copy the original PDF without overlay and warn
            msg = f"Overlay failed for {doc['p_number']} {doc['filename']}: {e}"
            print(msg)
            overlay_warnings.append({"filename": doc["filename"], "p_number": doc["p_number"], "reason": str(e)})
            real_src = os.path.realpath(pdf_path)
            if os.path.exists(overlay_path):
                os.remove(overlay_path)
            shutil.copy2(real_src, overlay_path)
            doc["pdf_path"] = overlay_path

        try:
            real_overlay = os.path.realpath(doc["pdf_path"])
            if os.path.getsize(real_overlay) < 500 * 1024 * 1024:
                d = fitz.open(real_overlay)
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
    result = create_master_pdf(documents, master_pdf_path)

    if isinstance(result, list):
        # Multiple volumes created
        for vol in result:
            key = f"master_pdf_{vol['volume']}" if vol["volume"] > 1 else "master_pdf"
            output_files[key] = vol["path"]
    else:
        output_files["master_pdf"] = master_pdf_path

    report("Creating Index file", 1, 3)
    index_path = os.path.join(output_dir, "P_Number_Index.xlsx")
    create_index_excel(documents, index_path)
    output_files["index"] = index_path

    def text_progress(current, total, filename):
        report("Extracting text", current, total, filename)

    text_path = os.path.join(output_dir, "Text_Extraction.txt")
    create_text_extraction_file(documents, text_path, progress_callback=text_progress,
                                use_original=True)
    output_files["text"] = text_path

    report("Complete", 3, 3)

    return documents, duplicates, output_files, failed_files, overlay_warnings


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

    def text_progress_gen(current, total, filename):
        report("Extracting text", current, total, filename)

    text_path = os.path.join(output_dir, "Text_Extraction.txt")
    create_text_extraction_file(documents, text_path, progress_callback=text_progress_gen)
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
