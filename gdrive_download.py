"""
Download all files from a public Google Drive folder.
Uses web scraping to handle pagination for large folders (2000+ files).

Usage:
    python gdrive_download.py <folder_url_or_id> [output_dir]
"""

import os
import sys
import re
import json
import time
import requests
from urllib.parse import quote


def get_folder_id(url_or_id):
    if "drive.google.com" in url_or_id:
        match = re.search(r"folders/([a-zA-Z0-9_-]+)", url_or_id)
        if match:
            return match.group(1)
    return url_or_id


def list_files_via_web(folder_id):
    """
    Scrape file list from Google Drive folder page.
    Uses the internal API endpoint that returns JSON with pagination.
    """
    all_files = []
    page_token = None

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    })

    while True:
        # Use the Google Drive explore API
        url = "https://clients6.google.com/drive/v2beta/files"
        params = {
            "openDrive": "true",
            "reason": "102",
            "syncType": "0",
            "errorRecovery": "false",
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "kind,nextPageToken,items(id,title,mimeType,fileSize)",
            "appDataFilter": "NO_APP_DATA",
            "spaces": "drive",
            "maxResults": "500",
            "orderBy": "title",
            "key": "AIzaSyC1qbk75NzWBvSaDh6KnUvTlbc2Bw1QMkk",  # Public web key
        }

        if page_token:
            params["pageToken"] = page_token

        try:
            resp = session.get(url, params=params, timeout=30)
            if resp.status_code != 200:
                print(f"  API returned {resp.status_code}, trying alternative method...")
                break

            data = resp.json()
            items = data.get("items", [])

            for item in items:
                all_files.append({
                    "id": item["id"],
                    "name": item["title"],
                    "mimeType": item.get("mimeType", ""),
                    "size": int(item.get("fileSize", 0)),
                })

            print(f"  Found {len(all_files)} files so far...")

            page_token = data.get("nextPageToken")
            if not page_token or not items:
                break

        except Exception as e:
            print(f"  Error listing: {e}")
            break

    return all_files


def download_file_gdown(file_id, filepath):
    """Download a file using gdown (handles large files & confirmations)."""
    import gdown
    url = f"https://drive.google.com/uc?id={file_id}"
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    gdown.download(url, filepath, quiet=True, fuzzy=True)


def download_file_requests(file_id, filepath):
    """Download a file using requests (fallback)."""
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    session = requests.Session()
    resp = session.get(url, stream=True, timeout=60)

    # Handle virus scan warning for large files
    if "confirm" in resp.text[:5000]:
        confirm_match = re.search(r'confirm=([0-9A-Za-z_-]+)', resp.text)
        if confirm_match:
            url += f"&confirm={confirm_match.group(1)}"
            resp = session.get(url, stream=True, timeout=60)

    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "wb") as f:
        for chunk in resp.iter_content(32768):
            if chunk:
                f.write(chunk)


def download_all(folder_id, output_dir):
    """Download all files from folder."""
    print("Listing all files (with pagination)...")
    files = list_files_via_web(folder_id)

    if not files:
        print("No files found via API, falling back to gdown...")
        import gdown
        url = f"https://drive.google.com/drive/folders/{folder_id}"
        gdown.download_folder(url, output=output_dir, remaining_ok=True)
        total = sum(1 for _, _, fs in os.walk(output_dir) for f in fs)
        print(f"Downloaded {total} files via gdown")
        return

    print(f"\nTotal files to download: {len(files)}")

    # Filter out Google-native formats and folders
    downloadable = []
    folders = []
    for f in files:
        if f["mimeType"] == "application/vnd.google-apps.folder":
            folders.append(f)
        elif f["mimeType"].startswith("application/vnd.google-apps."):
            pass  # Skip Docs, Sheets, etc.
        else:
            downloadable.append(f)

    print(f"Downloadable files: {len(downloadable)}")
    print(f"Subfolders: {len(folders)}")

    os.makedirs(output_dir, exist_ok=True)

    # Download files
    downloaded = 0
    skipped = 0
    errors = 0

    for i, f in enumerate(downloadable):
        filepath = os.path.join(output_dir, f["name"])

        # Skip already downloaded
        if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
            skipped += 1
            continue

        try:
            print(f"[{i+1}/{len(downloadable)}] {f['name']} ({f['size'] / 1024:.0f} KB)")
            download_file_gdown(f["id"], filepath)
            downloaded += 1

            # Rate limit: small delay every 50 files
            if downloaded % 50 == 0:
                print(f"  ... pausing 5s (rate limit) ...")
                time.sleep(5)

        except Exception as e:
            print(f"  ERROR: {e}")
            errors += 1
            if "rate" in str(e).lower() or "quota" in str(e).lower():
                print("  Rate limited, waiting 60s...")
                time.sleep(60)

    # Handle subfolders recursively
    for folder in folders:
        subfolder_path = os.path.join(output_dir, folder["name"])
        print(f"\n[Subfolder] {folder['name']}/")
        download_all(folder["id"], subfolder_path)

    print(f"\nDone: {downloaded} new, {skipped} already existed, {errors} errors")


def main():
    if len(sys.argv) < 2:
        print("Usage: python gdrive_download.py <folder_url_or_id> [output_dir]")
        sys.exit(1)

    folder_url = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "downloads"

    folder_id = get_folder_id(folder_url)
    print(f"Folder ID: {folder_id}")
    print(f"Output: {output_dir}\n")

    download_all(folder_id, output_dir)

    total = sum(1 for _, _, fs in os.walk(output_dir) for f in fs)
    print(f"\nTotal files on disk: {total}")


if __name__ == "__main__":
    main()
