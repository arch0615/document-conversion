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
    ".png", ".gif", ".bmp", ".tiff", ".tif", ".msg"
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
            documents, duplicates, output_files, failed_files = process_files(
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

    thread = threading.Thread(target=run_pipeline, daemon=True)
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

    thread = threading.Thread(target=run_generate, daemon=True)
    thread.start()

    return jsonify({"status": "processing", "message": "Generating outputs"})


@app.route("/preview/<p_number>")
def preview_doc(p_number):
    """Return page count and info for a processed document."""
    import fitz
    final_dir = os.path.join(OUTPUT_DIR, "final_pdfs")
    if not os.path.isdir(final_dir):
        return jsonify({"error": "No processed files"}), 404

    for fname in os.listdir(final_dir):
        if fname.startswith(p_number + "_"):
            pdf_path = os.path.join(final_dir, fname)
            doc = fitz.open(pdf_path)
            page_count = len(doc)
            doc.close()
            return jsonify({"p_number": p_number, "filename": fname, "pages": page_count})

    return jsonify({"error": "Document not found"}), 404


@app.route("/preview/<p_number>/page/<int:page_num>")
def preview_page(p_number, page_num):
    """Render a single page of a processed document as a PNG image."""
    import fitz
    final_dir = os.path.join(OUTPUT_DIR, "final_pdfs")
    if not os.path.isdir(final_dir):
        return jsonify({"error": "No processed files"}), 404

    for fname in os.listdir(final_dir):
        if fname.startswith(p_number + "_"):
            pdf_path = os.path.join(final_dir, fname)
            doc = fitz.open(pdf_path)

            if page_num < 1 or page_num > len(doc):
                doc.close()
                return jsonify({"error": f"Page {page_num} not found"}), 404

            page = doc[page_num - 1]
            pix = page.get_pixmap(dpi=150)
            img_bytes = pix.tobytes("png")
            doc.close()

            from io import BytesIO
            return send_file(
                BytesIO(img_bytes),
                mimetype="image/png",
                download_name=f"{p_number}_page{page_num}.png"
            )

    return jsonify({"error": "Document not found"}), 404


@app.route("/download/<filetype>")
def download_file(filetype):
    file_map = {
        "master_pdf": ("Master_Bundle.pdf", "application/pdf"),
        "index": ("P_Number_Index.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        "text": ("Text_Extraction.txt", "text/plain"),
    }

    if filetype not in file_map:
        return jsonify({"error": "Invalid file type"}), 400

    filename, mimetype = file_map[filetype]
    filepath = os.path.join(OUTPUT_DIR, filename)

    if not os.path.exists(filepath):
        return jsonify({"error": "File not generated yet. Process files first."}), 404

    return send_file(filepath, as_attachment=True, download_name=filename, mimetype=mimetype)


@app.route("/delete/<filename>", methods=["DELETE"])
def delete_file(filename):
    filepath = os.path.join(UPLOAD_DIR, secure_filename(filename))
    if os.path.exists(filepath):
        os.remove(filepath)
        return jsonify({"deleted": filename})
    return jsonify({"error": "File not found"}), 404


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
    app.run(debug=True, host="0.0.0.0", port=5050)
