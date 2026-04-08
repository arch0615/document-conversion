"""
Re-overlay script: re-applies the new direct-stamp overlay to all documents
using temp_pdfs (pre-overlay originals) and regenerates all output files.

Reads existing final_pdfs/ filenames for P-number→temp_pdf mapping,
re-extracts metadata from each temp PDF, applies the new overlay,
and regenerates Master PDF, Index, and Text Extraction.
"""

import os
import sys
import json
import fitz

# Add project root to path
sys.path.insert(0, os.path.dirname(__file__))

from processing.metadata import extract_metadata
from processing.overlay import add_metadata_overlay
from processing.master_pdf import create_master_pdf
from processing.index_file import create_index_excel
from processing.text_extract import create_text_extraction_file
from processing.ai_extract import extract_metadata_with_ai, ocr_page, CACHE_DIR, _cache_key

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")
TEMP_PDF_DIR = os.path.join(OUTPUT_DIR, "temp_pdfs")
FINAL_PDF_DIR = os.path.join(OUTPUT_DIR, "final_pdfs")
AI_CACHE_DIR = os.path.join(OUTPUT_DIR, "ai_cache")


def load_ai_cache(filename, pdf_path):
    """Try to load cached AI metadata for a file."""
    # Try content-based cache key (matches how ai_extract.py caches)
    try:
        text = ocr_page(pdf_path, page_num=0)
        if text and len(text.strip()) >= 10:
            cache_key = _cache_key(text[:2000], filename)
        else:
            cache_key = _cache_key(f"(No text extracted. Filename only: {filename})", filename)

        cache_path = os.path.join(AI_CACHE_DIR, f"{cache_key}.json")
        if os.path.exists(cache_path):
            with open(cache_path) as f:
                return json.load(f)
    except Exception:
        pass
    return None


def build_document_list():
    """Build ordered document list from existing final_pdfs filenames."""
    final_files = sorted(os.listdir(FINAL_PDF_DIR))

    documents = []
    for fname in final_files:
        # Parse P-number and temp filename
        parts = fname.split("_", 1)
        if len(parts) != 2:
            print(f"  SKIP (bad name): {fname}")
            continue

        p_number = parts[0]
        temp_name = parts[1]
        temp_path = os.path.join(TEMP_PDF_DIR, temp_name)

        if not os.path.exists(temp_path):
            print(f"  SKIP (no temp PDF): {fname}")
            continue

        documents.append({
            "p_number": p_number,
            "temp_pdf_path": temp_path,
            "temp_name": temp_name,
            "final_name": fname,
        })

    return documents


def extract_all_metadata(documents):
    """Extract metadata for each document from its temp PDF."""
    total = len(documents)
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    for idx, doc in enumerate(documents):
        temp_path = doc["temp_pdf_path"]
        temp_name = doc["temp_name"]

        print(f"  [{idx+1}/{total}] Extracting metadata: {temp_name[:60]}")

        # Extract metadata from the PDF itself
        try:
            meta = extract_metadata(temp_path)
        except Exception as e:
            print(f"    Metadata extraction failed: {e}")
            meta = {
                "date": None, "date_str": "not available",
                "sender": "not available", "recipient": "not available",
                "subject": "not available", "attachments": [],
                "type": "pdf", "filename": temp_name,
            }

        # Try AI cache for missing fields
        if meta.get("sender") == "not available" or meta.get("recipient") == "not available":
            ai_result = load_ai_cache(temp_name, temp_path)
            if ai_result:
                for field in ["sender", "recipient", "subject"]:
                    val = ai_result.get(field, "not available")
                    if val and val != "not available" and meta.get(field) == "not available":
                        meta[field] = val
                if ai_result.get("language"):
                    meta["language"] = ai_result["language"].upper()[:2]
                ai_date = ai_result.get("date", "not available")
                if ai_date and ai_date != "not available" and meta.get("date_str") == "not available":
                    meta["date_str"] = ai_date

        # Merge metadata into document dict
        doc["filename"] = temp_name
        doc["date"] = meta.get("date")
        doc["date_str"] = meta.get("date_str", "not available")
        doc["sender"] = meta.get("sender", "not available")
        doc["recipient"] = meta.get("recipient", "not available")
        doc["subject"] = meta.get("subject", "not available")
        doc["language"] = meta.get("language", "")
        doc["type"] = meta.get("type", "pdf")
        doc["attachments"] = meta.get("attachments", [])

        # Get page count
        try:
            d = fitz.open(temp_path)
            doc["page_count"] = len(d)
            d.close()
        except Exception:
            doc["page_count"] = 1


def apply_overlays(documents):
    """Apply new direct-stamp overlay to each document."""
    total = len(documents)
    warnings = []

    for idx, doc in enumerate(documents):
        temp_path = doc["temp_pdf_path"]
        output_path = os.path.join(FINAL_PDF_DIR, doc["final_name"])

        print(f"  [{idx+1}/{total}] Overlay: {doc['p_number']} {doc['temp_name'][:50]}")

        try:
            add_metadata_overlay(temp_path, doc, output_path)
            doc["pdf_path"] = output_path
            doc["original_pdf_path"] = temp_path
        except Exception as e:
            print(f"    FAILED: {e}")
            warnings.append({"p_number": doc["p_number"], "filename": doc["filename"], "reason": str(e)})
            # Copy original without overlay
            import shutil
            shutil.copy2(temp_path, output_path)
            doc["pdf_path"] = output_path
            doc["original_pdf_path"] = temp_path

        # Update page count from overlaid file
        try:
            d = fitz.open(output_path)
            doc["page_count"] = len(d)
            d.close()
        except Exception:
            pass

    return warnings


def calculate_page_ranges(documents):
    """Calculate cumulative page ranges."""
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


def generate_outputs(documents):
    """Generate Master PDF, Index, and Text Extraction."""
    output_files = {}

    print("  Creating Master PDF...")
    master_path = os.path.join(OUTPUT_DIR, "Master_Bundle.pdf")
    result = create_master_pdf(documents, master_path)
    if isinstance(result, list):
        for vol in result:
            key = f"master_pdf_{vol['volume']}" if vol["volume"] > 1 else "master_pdf"
            output_files[key] = vol["path"]
    else:
        output_files["master_pdf"] = master_path
        print(f"    Master PDF: {result} pages")

    print("  Creating Index...")
    index_path = os.path.join(OUTPUT_DIR, "P_Number_Index.xlsx")
    create_index_excel(documents, index_path)
    output_files["index"] = index_path

    print("  Extracting text (from original PDFs)...")
    text_path = os.path.join(OUTPUT_DIR, "Text_Extraction.txt")

    def text_progress(current, total, filename):
        if current % 50 == 0 or current == total:
            print(f"    [{current}/{total}] {filename[:50]}")

    create_text_extraction_file(documents, text_path, progress_callback=text_progress,
                                use_original=True)
    output_files["text"] = text_path

    return output_files


def save_state(documents, output_files, warnings):
    """Save state to _state.json."""
    doc_list = []
    for doc in documents:
        doc_list.append({
            "p_number": doc["p_number"],
            "filename": doc["filename"],
            "date": doc["date_str"],
            "sender": doc["sender"],
            "recipient": doc["recipient"],
            "subject": doc["subject"],
            "type": doc.get("type", "pdf").upper(),
            "page_count": doc["page_count"],
            "page_range": doc["page_range"],
            "attachments": doc.get("attachments", []),
            "language": doc.get("language", ""),
        })

    available_downloads = {}
    for key, path in output_files.items():
        if os.path.exists(path):
            available_downloads[key] = {
                "filename": os.path.basename(path),
                "size": os.path.getsize(path),
            }

    state = {
        "documents": doc_list,
        "duplicates": [],
        "failed": [],
        "overlay_warnings": warnings,
        "downloads": available_downloads,
        "status": "done",
        "total": len(doc_list),
        "error": None,
    }

    state_path = os.path.join(OUTPUT_DIR, "_state.json")
    with open(state_path, "w") as f:
        json.dump(state, f, indent=2)
    print(f"  State saved: {len(doc_list)} documents")


def main():
    print("=" * 60)
    print("RE-OVERLAY: Rebuilding all outputs with new direct-stamp overlay")
    print("=" * 60)

    print(f"\nStep 1/5: Building document list from final_pdfs...")
    documents = build_document_list()
    print(f"  Found {len(documents)} documents")

    print(f"\nStep 2/5: Extracting metadata from temp PDFs...")
    extract_all_metadata(documents)

    print(f"\nStep 3/5: Applying new overlay to all documents...")
    warnings = apply_overlays(documents)
    if warnings:
        print(f"  {len(warnings)} overlay warnings!")
        for w in warnings:
            print(f"    {w['p_number']}: {w['reason']}")
    else:
        print("  All overlays applied successfully")

    print(f"\nStep 4/5: Calculating page ranges...")
    calculate_page_ranges(documents)
    total_pages = sum(d["page_count"] for d in documents)
    print(f"  Total pages: {total_pages}")

    print(f"\nStep 5/5: Generating output files...")
    output_files = generate_outputs(documents)

    print(f"\nSaving state...")
    save_state(documents, output_files, warnings)

    print(f"\n{'=' * 60}")
    print("DONE!")
    print(f"  Documents: {len(documents)}")
    print(f"  Total pages: {total_pages}")
    print(f"  Overlay warnings: {len(warnings)}")
    for key, path in output_files.items():
        size_mb = os.path.getsize(path) / (1024 * 1024)
        print(f"  {key}: {os.path.basename(path)} ({size_mb:.1f} MB)")
    print("=" * 60)


if __name__ == "__main__":
    main()
