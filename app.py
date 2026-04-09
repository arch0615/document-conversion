"""Flask web application for document processing."""

import json
import os
import threading
from flask import (
    Flask, render_template, request, jsonify,
    send_file, redirect, url_for, session
)
from werkzeug.utils import secure_filename

from processing.pipeline import process_files, generate_outputs
from processing.ai_extract import process_missing_metadata

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "docbundle-secret-key-change-in-production-2026")

# ─── Auth Config ───
AUTH_USERNAME = os.environ.get("AUTH_USER", "admin")
AUTH_PASSWORD = os.environ.get("AUTH_PASS", "docbundle2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
STATE_FILE = os.path.join(OUTPUT_DIR, "_state.json")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

ALLOWED_EXTENSIONS = {
    ".eml", ".pdf", ".doc", ".docx", ".jpg", ".jpeg",
    ".png", ".gif", ".bmp", ".tiff", ".tif", ".msg",
    ".rtf", ".odt", ".odg", ".txt", ".xlsx",
}

# ─── Persistent State ───
progress = {
    "step": "",
    "current": 0,
    "total": 0,
    "filename": "",
    "percent": 0,
    "status": "idle",
}


def save_state(data):
    """Save processing results to disk."""
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(data, f)
    except Exception:
        pass


def load_state():
    """Load processing results from disk."""
    default = {
        "documents": [],
        "duplicates": [],
        "failed": [],
        "downloads": {},
        "status": "idle",
        "total": 0,
        "error": None,
    }
    try:
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    return default


def allowed_file(filename):
    ext = os.path.splitext(filename)[1].lower()
    return ext in ALLOWED_EXTENSIONS


# Sync progress with actual state on startup (prevents stuck "processing" after crash)
_state = load_state()
if _state.get("documents") and len(_state["documents"]) > 0:
    progress["status"] = "done"
    progress["step"] = "Complete"
    progress["percent"] = 100


# ─── Auth ───
@app.before_request
def require_login():
    open_routes = ("login", "static")
    if request.endpoint in open_routes:
        return
    if not session.get("logged_in"):
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        if username == AUTH_USERNAME and password == AUTH_PASSWORD:
            session["logged_in"] = True
            session["username"] = username
            return redirect(url_for("index"))
        error = "Invalid username or password"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ─── Pages ───
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/upload", methods=["POST"])
def upload_files():
    if "files" not in request.files:
        return jsonify({"error": "No files provided"}), 400

    files = request.files.getlist("files")
    uploaded = []

    for f in files:
        if f.filename and allowed_file(f.filename):
            filename = secure_filename(f.filename)
            filepath = os.path.join(UPLOAD_DIR, filename)
            f.save(filepath)
            uploaded.append(filename)

    return jsonify({"uploaded": uploaded, "count": len(uploaded)})


@app.route("/files", methods=["GET"])
def list_uploaded_files():
    files = []
    for fname in sorted(os.listdir(UPLOAD_DIR)):
        fpath = os.path.join(UPLOAD_DIR, fname)
        if os.path.isfile(fpath):
            ext = os.path.splitext(fname)[1].lower()
            files.append({
                "name": fname,
                "size": os.path.getsize(fpath),
                "type": ext.lstrip(".").upper(),
            })
    return jsonify({"files": files, "count": len(files)})


@app.route("/process", methods=["POST"])
def process():
    if progress["status"] == "processing":
        return jsonify({"error": "Already processing"}), 409

    progress["status"] = "processing"
    progress["step"] = "Starting..."
    progress["current"] = 0
    progress["total"] = 0
    progress["filename"] = ""
    progress["percent"] = 0

    def run_pipeline():
        try:
            documents, duplicates, output_files, failed_files, overlay_warnings = process_files(
                UPLOAD_DIR, OUTPUT_DIR, progress_callback=update_progress
            )

            doc_list = []
            for doc in documents:
                doc_list.append({
                    "p_number": doc["p_number"],
                    "filename": doc["filename"],
                    "date": doc["date_str"],
                    "sender": doc["sender"],
                    "recipient": doc["recipient"],
                    "subject": doc["subject"],
                    "type": doc["type"].upper(),
                    "page_count": doc["page_count"],
                    "page_range": doc["page_range"],
                    "attachments": doc.get("attachments", []),
                    "language": doc.get("language", ""),
                })

            dup_list = [os.path.basename(d) for d in duplicates]

            available_downloads = {}
            for key, path in output_files.items():
                if os.path.exists(path):
                    available_downloads[key] = {
                        "filename": os.path.basename(path),
                        "size": os.path.getsize(path),
                    }

            state = {
                "documents": doc_list,
                "duplicates": dup_list,
                "failed": failed_files,
                "overlay_warnings": overlay_warnings,
                "downloads": available_downloads,
                "status": "done",
                "total": len(doc_list),
                "error": None,
            }
            save_state(state)

            progress["step"] = "Complete"
            progress["percent"] = 100
            progress["status"] = "done"

        except Exception as e:
            progress["status"] = "error"
            progress["step"] = f"Error: {str(e)}"
            save_state({"status": "error", "error": str(e),
                        "documents": [], "duplicates": [], "failed": [],
                        "downloads": {}, "total": 0})
            import traceback
            traceback.print_exc()

    thread = threading.Thread(target=run_pipeline, daemon=True, name="pipeline")
    thread.start()

    return jsonify({"status": "processing", "message": "Pipeline started"})


def update_progress(step, current, total, filename=""):
    progress["step"] = step
    progress["current"] = current
    progress["total"] = total
    progress["filename"] = filename
    progress["percent"] = int((current / total) * 100) if total > 0 else 0


@app.route("/progress", methods=["GET"])
def get_progress():
    # Safety check: if progress says "processing" but no thread is actually running,
    # it means a previous run crashed. Reset to idle/done.
    if progress["status"] == "processing":
        import threading
        pipeline_running = any(t.name == "pipeline" for t in threading.enumerate())
        if not pipeline_running:
            state = load_state()
            if state.get("documents") and len(state["documents"]) > 0:
                progress["status"] = "done"
                progress["step"] = "Complete"
                progress["percent"] = 100
            else:
                progress["status"] = "idle"
                progress["step"] = ""
                progress["percent"] = 0
    return jsonify(progress)


@app.route("/results", methods=["GET"])
def results():
    return jsonify(load_state())


@app.route("/generate", methods=["POST"])
def generate():
    """Regenerate output files (Master PDF, Index, Text) from existing results."""
    if progress["status"] == "processing":
        return jsonify({"error": "Already processing"}), 409

    progress["status"] = "processing"
    progress["step"] = "Generating outputs..."
    progress["current"] = 0
    progress["total"] = 0
    progress["filename"] = ""
    progress["percent"] = 0

    def run_generate():
        try:
            generate_outputs(OUTPUT_DIR, progress_callback=update_progress)
            progress["step"] = "Complete"
            progress["percent"] = 100
            progress["status"] = "done"
        except Exception as e:
            progress["status"] = "error"
            progress["step"] = f"Error: {str(e)}"
            import traceback
            traceback.print_exc()

    thread = threading.Thread(target=run_generate, daemon=True, name="pipeline")
    thread.start()

    return jsonify({"status": "processing", "message": "Generating outputs"})


@app.route("/ai-extract", methods=["POST"])
def ai_extract():
    """Use AI to extract metadata from documents with missing sender/recipient."""
    if progress["status"] == "processing":
        return jsonify({"error": "Already processing"}), 409

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        data = request.get_json() or {}
        api_key = data.get("api_key", "")

    if not api_key:
        return jsonify({"error": "No API key. Set ANTHROPIC_API_KEY or pass api_key in request."}), 400

    if not os.path.exists(STATE_FILE):
        return jsonify({"error": "No processed results. Run Process All first."}), 404

    progress["status"] = "processing"
    progress["step"] = "AI metadata extraction..."
    progress["current"] = 0
    progress["total"] = 0
    progress["filename"] = ""
    progress["percent"] = 0

    def run_ai_extract():
        try:
            final_dir = os.path.join(OUTPUT_DIR, "final_pdfs")
            result = process_missing_metadata(
                STATE_FILE, UPLOAD_DIR, final_dir, api_key,
                progress_callback=update_progress
            )
            progress["step"] = f"Complete — {result['updated']} documents updated"
            progress["percent"] = 100
            progress["status"] = "done"
        except Exception as e:
            progress["status"] = "error"
            progress["step"] = f"Error: {str(e)}"
            import traceback
            traceback.print_exc()

    thread = threading.Thread(target=run_ai_extract, daemon=True)
    thread.start()

    return jsonify({"status": "processing", "message": "AI extraction started"})


def _get_doc_meta(p_number):
    """Get document metadata from state for a P-number."""
    state = load_state()
    for d in state.get("documents", []):
        if d.get("p_number") == p_number:
            return d
    return None


def _find_final_pdf(p_number):
    """Find the final PDF path for a P-number."""
    final_dir = os.path.join(OUTPUT_DIR, "final_pdfs")
    if not os.path.isdir(final_dir):
        return None
    for fname in os.listdir(final_dir):
        if fname.startswith(p_number + "_"):
            path = os.path.join(final_dir, fname)
            return os.path.realpath(path)
    return None


def _render_page_with_overlay(pdf_path, page_num, doc_meta, dpi=150):
    """Render a PDF page as PNG with metadata header overlay on page 1."""
    import fitz
    from PIL import Image
    import io

    doc = fitz.open(pdf_path)
    if page_num < 0 or page_num >= len(doc):
        doc.close()
        return None

    page = doc[page_num]
    pix = page.get_pixmap(dpi=dpi)
    img_bytes = pix.tobytes("png")
    doc.close()

    # Only add overlay on the first page
    if page_num != 0 or not doc_meta:
        return img_bytes

    # Draw metadata header on the rendered image
    img = Image.open(io.BytesIO(img_bytes))
    from PIL import ImageDraw, ImageFont

    draw = ImageDraw.Draw(img)
    w = img.width
    header_h = int(70 * dpi / 72)

    # Draw header background
    draw.rectangle([0, 0, w, header_h], fill=(237, 242, 251), outline=(153, 173, 204))

    # Use default font
    try:
        font_large = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(14 * dpi / 72))
        font_small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", int(9 * dpi / 72))
        font_label = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", int(8 * dpi / 72))
    except Exception:
        font_large = ImageFont.load_default()
        font_small = font_large
        font_label = font_large

    p_number = doc_meta.get("p_number", "")
    date_str = doc_meta.get("date", "not available")
    sender = doc_meta.get("sender", "not available") or "not available"
    recipient = doc_meta.get("recipient", "not available") or "not available"
    subject = doc_meta.get("subject", "not available") or "not available"

    m = int(10 * dpi / 72)
    line_h = int(14 * dpi / 72)

    # P-number
    draw.text((m, m), p_number, fill=(25, 56, 148), font=font_large)

    # Date on right
    date_text = f"Date: {date_str}"
    bbox = draw.textbbox((0, 0), date_text, font=font_small)
    draw.text((w - (bbox[2] - bbox[0]) - m, m), date_text, fill=(89, 102, 128), font=font_small)

    # From / To / Subject
    y = m + line_h + int(4 * dpi / 72)
    for label, value in [("From:", sender), ("To:", recipient), ("Subject:", subject)]:
        val = value[:80] + "..." if len(value) > 80 else value
        draw.text((m, y), label, fill=(89, 102, 128), font=font_label)
        draw.text((m + int(45 * dpi / 72), y), val, fill=(25, 25, 38), font=font_label)
        y += line_h

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@app.route("/preview/<p_number>")
def preview_doc(p_number):
    """Return page count and info for a processed document."""
    import fitz
    pdf_path = _find_final_pdf(p_number)
    if not pdf_path:
        return jsonify({"error": "Document not found"}), 404

    doc = fitz.open(pdf_path)
    page_count = len(doc)
    doc.close()

    return jsonify({"p_number": p_number, "filename": os.path.basename(pdf_path), "pages": page_count})


@app.route("/preview/<p_number>/page/<int:page_num>")
def preview_page(p_number, page_num):
    """Render a single page with metadata overlay on page 1."""
    from io import BytesIO

    pdf_path = _find_final_pdf(p_number)
    if not pdf_path:
        return jsonify({"error": "Document not found"}), 404

    doc_meta = _get_doc_meta(p_number)

    img_bytes = _render_page_with_overlay(pdf_path, page_num - 1, doc_meta)
    if not img_bytes:
        return jsonify({"error": f"Page {page_num} not found"}), 404

    return send_file(
        BytesIO(img_bytes),
        mimetype="image/png",
        download_name=f"{p_number}_page{page_num}.png"
    )


@app.route("/download/<filetype>")
def download_file(filetype):
    file_map = {
        "index": ("P_Number_Index.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "text": ("Text_Extraction.txt", "text/plain"),
    }

    # Handle volume downloads: master_pdf, master_pdf_1, master_pdf_2, etc.
    if filetype == "master_pdf" or filetype.startswith("master_pdf_"):
        if filetype == "master_pdf":
            # Try single file first, then vol1
            for fname in ["Master_Bundle.pdf", "Master_Bundle_Vol1.pdf"]:
                fpath = os.path.join(OUTPUT_DIR, fname)
                if os.path.exists(fpath):
                    return send_file(fpath, as_attachment=True, download_name=fname, mimetype="application/pdf")
        else:
            vol_num = filetype.replace("master_pdf_", "")
            fname = f"Master_Bundle_Vol{vol_num}.pdf"
            fpath = os.path.join(OUTPUT_DIR, fname)
            if os.path.exists(fpath):
                return send_file(fpath, as_attachment=True, download_name=fname, mimetype="application/pdf")

        return jsonify({"error": "File not generated yet. Click Generate Outputs."}), 404

    if filetype not in file_map:
        return jsonify({"error": "Invalid file type"}), 400

    filename, mimetype = file_map[filetype]
    filepath = os.path.join(OUTPUT_DIR, filename)

    if not os.path.exists(filepath):
        return jsonify({"error": "File not generated yet. Click Generate Outputs."}), 404

    return send_file(filepath, as_attachment=True, download_name=filename, mimetype="application/pdf")


@app.route("/delete/<filename>", methods=["DELETE"])
def delete_file(filename):
    filepath = os.path.join(UPLOAD_DIR, secure_filename(filename))
    if os.path.exists(filepath):
        os.remove(filepath)
        return jsonify({"deleted": filename})
    return jsonify({"error": "File not found"}), 404


@app.route("/delete-bulk", methods=["POST"])
def delete_bulk():
    """Delete multiple uploaded files at once."""
    data = request.get_json()
    filenames = data.get("files", [])
    deleted = []
    for fname in filenames:
        filepath = os.path.join(UPLOAD_DIR, secure_filename(fname))
        if os.path.exists(filepath):
            os.remove(filepath)
            deleted.append(fname)
    return jsonify({"deleted": deleted, "count": len(deleted)})


@app.route("/clear", methods=["POST"])
def clear_uploads():
    for fname in os.listdir(UPLOAD_DIR):
        fpath = os.path.join(UPLOAD_DIR, fname)
        if os.path.isfile(fpath):
            os.remove(fpath)
    save_state({"documents": [], "duplicates": [], "failed": [],
                "downloads": {}, "status": "idle", "total": 0, "error": None})
    progress["status"] = "idle"
    return jsonify({"status": "cleared"})


if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5050)
