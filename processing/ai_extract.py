"""AI-powered metadata extraction using Claude API for scanned documents."""

import os
import json
import subprocess
import hashlib
import base64
import fitz  # PyMuPDF
import anthropic

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output", "ai_cache")
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB
MAX_IMAGE_SIZE = 20 * 1024 * 1024  # 20 MB for vision API

EXTRACT_PROMPT = """IMPORTANT: The filename often contains key metadata. For example:
- "07.02.2011 SwissMed Medical consultation report - Patient A.pdf" means sender=SwissMed, recipient=Patient A, subject=Medical consultation report
- "25.03.15 Lettre à ChPn Tribunal.docx" means recipient=Tribunal, subject=Lettre à ChPn
- "01.12.15 MBP to prosecutor FIRE.docx" means sender=MBP, recipient=Prosecutor

Extract the following fields. Use the filename AND document content together. If a field cannot be determined from either source, write "not available".

Return ONLY valid JSON with these exact keys:
{
  "sender": "name or organization who sent/wrote this document",
  "recipient": "name or organization this was sent to",
  "subject": "brief subject/topic of the document (max 80 chars)",
  "language": "FR or EN or DE (primary language of the document)",
  "date": "DD/MM/YYYY format if a date is visible in the document"
}"""


def get_cache_path(text_hash):
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"{text_hash}.json")


def _parse_ai_response(response_text):
    """Parse JSON from AI response."""
    if "{" in response_text:
        json_str = response_text[response_text.index("{"):response_text.rindex("}") + 1]
        return json.loads(json_str)
    return None


def _cache_key(identifier, filename):
    return hashlib.md5((identifier + filename).encode()).hexdigest()


def ocr_page(pdf_path, page_num=0):
    """Extract text from a PDF page, with OCR fallback."""
    real_path = os.path.realpath(pdf_path)

    if os.path.getsize(real_path) > MAX_FILE_SIZE:
        return ""

    try:
        doc = fitz.open(real_path)
        if len(doc) == 0:
            doc.close()
            return ""

        page = doc[page_num]
        text = page.get_text().strip()
        if len(text) > 50:
            doc.close()
            return text

        # Fall back to OCR via tesseract
        pix = page.get_pixmap(dpi=200)
        img_bytes = pix.tobytes("png")
        doc.close()

        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(img_bytes)
            tmp_path = tmp.name

        try:
            result = subprocess.run(
                ["tesseract", tmp_path, "stdout", "-l", "eng+fra+deu", "--psm", "6"],
                capture_output=True, text=True, timeout=30
            )
            return result.stdout.strip()
        finally:
            os.remove(tmp_path)

    except Exception as e:
        print(f"  OCR error for {pdf_path}: {e}")
        return ""


def extract_metadata_with_vision(image_path, filename, api_key):
    """
    Send an image directly to Claude Vision API to extract metadata.
    Works for screenshots, photos, scanned documents.
    """
    real_path = os.path.realpath(image_path)
    file_size = os.path.getsize(real_path)

    # Check cache
    cache_hash = _cache_key(f"vision_{file_size}_{os.path.getmtime(real_path)}", filename)
    cache_path = get_cache_path(cache_hash)
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                return json.load(f)
        except Exception:
            pass

    if file_size > MAX_IMAGE_SIZE:
        return None

    # Read and encode image
    ext = os.path.splitext(real_path)[1].lower()
    media_type_map = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".gif": "image/gif",
        ".bmp": "image/png", ".tiff": "image/png", ".tif": "image/png",
    }
    media_type = media_type_map.get(ext, "image/png")

    # For non-standard formats, convert to PNG first
    if ext in (".bmp", ".tiff", ".tif"):
        try:
            from PIL import Image
            import io
            img = Image.open(real_path)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            image_data = base64.standard_b64encode(buf.getvalue()).decode("utf-8")
            media_type = "image/png"
        except Exception:
            return None
    else:
        with open(real_path, "rb") as f:
            image_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic(api_key=api_key)

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_data,
                        }
                    },
                    {
                        "type": "text",
                        "text": f"Extract metadata from this document image. Filename: {filename}\n\n{EXTRACT_PROMPT}"
                    }
                ]
            }]
        )

        result_text = response.content[0].text.strip()
        result = _parse_ai_response(result_text)

        if result:
            with open(cache_path, "w") as f:
                json.dump(result, f)
            return result

    except Exception as e:
        print(f"  Vision AI error for {filename}: {e}")

    return None


def extract_metadata_with_pdf_vision(pdf_path, filename, api_key):
    """
    Render PDF first page to image, then send to Claude Vision.
    For scanned PDFs where OCR fails.
    """
    real_path = os.path.realpath(pdf_path)

    if os.path.getsize(real_path) > MAX_FILE_SIZE:
        return None

    # Check cache
    file_size = os.path.getsize(real_path)
    cache_hash = _cache_key(f"pdfvision_{file_size}_{os.path.getmtime(real_path)}", filename)
    cache_path = get_cache_path(cache_hash)
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                return json.load(f)
        except Exception:
            pass

    try:
        doc = fitz.open(real_path)
        if len(doc) == 0:
            doc.close()
            return None

        # Render first page at 150 DPI (good balance of quality vs size)
        pix = doc[0].get_pixmap(dpi=150)
        image_data = base64.standard_b64encode(pix.tobytes("png")).decode("utf-8")
        doc.close()

        client = anthropic.Anthropic(api_key=api_key)

        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": image_data,
                        }
                    },
                    {
                        "type": "text",
                        "text": f"Extract metadata from this document image. Filename: {filename}\n\n{EXTRACT_PROMPT}"
                    }
                ]
            }]
        )

        result_text = response.content[0].text.strip()
        result = _parse_ai_response(result_text)

        if result:
            with open(cache_path, "w") as f:
                json.dump(result, f)
            return result

    except Exception as e:
        print(f"  PDF Vision error for {filename}: {e}")

    return None


def extract_metadata_with_ai(text, filename, api_key):
    """
    Use Claude to extract metadata from document text (text-only mode).
    Results are cached by content hash.
    """
    if not text or len(text.strip()) < 10:
        return None

    # Check cache
    cache_hash = _cache_key(text[:1500], filename)
    cache_path = get_cache_path(cache_hash)
    if os.path.exists(cache_path):
        try:
            with open(cache_path) as f:
                return json.load(f)
        except Exception:
            pass

    client = anthropic.Anthropic(api_key=api_key)

    prompt = f"""Extract metadata from this document. The document filename is: {filename}

Document text (from OCR, may be empty for scanned documents):
---
{text[:3000]}
---

{EXTRACT_PROMPT}"""

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}]
        )

        result_text = response.content[0].text.strip()
        result = _parse_ai_response(result_text)

        if result:
            with open(cache_path, "w") as f:
                json.dump(result, f)
            return result

    except Exception as e:
        print(f"  AI error for {filename}: {e}")

    return None


def process_missing_metadata(state_file, uploads_dir, final_pdfs_dir, api_key, progress_callback=None):
    """
    Find documents with missing sender/recipient and use AI to extract metadata.
    Uses vision API for images and scanned PDFs, text API for others.
    Updates the state file in place.
    """
    with open(state_file) as f:
        state = json.load(f)

    docs = state["documents"]

    # Find docs missing sender OR recipient
    missing = [d for d in docs if
               d.get("sender", "not available") == "not available" or
               d.get("recipient", "not available") == "not available"]
    print(f"Documents needing AI extraction: {len(missing)}")

    updated = 0
    errors = 0

    image_exts = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif")

    for i, d in enumerate(missing):
        pnum = d["p_number"]
        filename = d["filename"]

        if progress_callback:
            progress_callback("AI metadata extraction", i + 1, len(missing), filename)

        # Find the source file (prefer original upload for images)
        ext = os.path.splitext(filename)[1].lower()
        upload_path = os.path.join(uploads_dir, filename)
        pdf_path = None

        for fn in os.listdir(final_pdfs_dir):
            if fn.startswith(pnum + "_"):
                pdf_path = os.path.join(final_pdfs_dir, fn)
                break

        result = None

        if ext in image_exts and os.path.exists(upload_path):
            # Images: send directly to Vision API
            result = extract_metadata_with_vision(upload_path, filename, api_key)

        elif ext == ".pdf":
            # PDFs: try text first, fall back to vision
            source = pdf_path or upload_path
            if source and os.path.exists(source):
                text = ocr_page(source, page_num=0)
                if text and len(text.strip()) >= 10:
                    result = extract_metadata_with_ai(text, filename, api_key)
                else:
                    # Scanned PDF — render to image and use vision
                    result = extract_metadata_with_pdf_vision(source, filename, api_key)

        else:
            # Other types: try text extraction
            source = pdf_path or upload_path
            if source and os.path.exists(source):
                text = ocr_page(source, page_num=0)
                if not text or len(text.strip()) < 10:
                    text = f"(No text extracted. Filename only: {filename})"
                result = extract_metadata_with_ai(text, filename, api_key)

        if not result:
            # Last resort: filename-only
            result = extract_metadata_with_ai(
                f"(No content available. Filename only: {filename})",
                filename, api_key
            )

        if not result:
            errors += 1
            continue

        # Update document metadata
        changed = False
        for field in ["sender", "recipient", "subject"]:
            val = result.get(field, "not available")
            if val and val != "not available":
                if d.get(field) == "not available":
                    d[field] = val
                    changed = True

        if result.get("language"):
            d["language"] = result["language"].upper()[:2]

        ai_date = result.get("date", "not available")
        if ai_date and ai_date != "not available" and d.get("date", "not available") == "not available":
            d["date"] = ai_date
            changed = True

        if changed:
            updated += 1

    # Save updated state
    state["documents"] = docs
    with open(state_file, "w") as f:
        json.dump(state, f)

    return {"total": len(missing), "updated": updated, "errors": errors}
