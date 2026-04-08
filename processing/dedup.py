"""Duplicate detection for documents — fast fingerprint-based."""

import hashlib
import os

SAMPLE_SIZE = 8192  # 8 KB from head + tail for fast fingerprint


def fast_fingerprint(filepath):
    """
    Create a fast fingerprint using file size + first/last 8KB.
    Much faster than full MD5 for large files.
    """
    size = os.path.getsize(filepath)
    h = hashlib.md5()
    h.update(str(size).encode())

    with open(filepath, "rb") as f:
        head = f.read(SAMPLE_SIZE)
        h.update(head)

        if size > SAMPLE_SIZE * 2:
            f.seek(-SAMPLE_SIZE, 2)
            tail = f.read(SAMPLE_SIZE)
            h.update(tail)

    return h.hexdigest()


def find_duplicates(file_list, progress_callback=None):
    """
    Find duplicate files by size + content fingerprint.
    Keeps the largest file (best quality) when duplicates found.
    Returns (unique_files, duplicates_list).
    """
    if not file_list:
        return [], []

    total = len(file_list)
    hash_map = {}

    for idx, filepath in enumerate(file_list):
        if progress_callback:
            progress_callback(idx + 1, total, os.path.basename(filepath))

        try:
            if os.path.getsize(filepath) == 0:
                continue
            h = fast_fingerprint(filepath)
            if h in hash_map:
                existing = hash_map[h]
                if os.path.getsize(filepath) > os.path.getsize(existing):
                    hash_map[h] = filepath
            else:
                hash_map[h] = filepath
        except OSError:
            continue

    unique_files = list(hash_map.values())
    unique_set = set(unique_files)
    duplicates = [f for f in file_list if f not in unique_set
                  and os.path.getsize(f) > 0]
    return unique_files, duplicates
