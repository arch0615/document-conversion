"""Create the Master PDF by merging all document PDFs in order.
Supports splitting into volumes to avoid disk/memory exhaustion."""

import os
import fitz  # PyMuPDF

# Max size per volume in bytes (2 GB)
MAX_VOLUME_BYTES = 2 * 1024 * 1024 * 1024
# Skip individual files larger than this when merging
MAX_SINGLE_FILE = 200 * 1024 * 1024  # 200 MB


def create_master_pdf(documents, output_path):
    """
    Merge document PDFs into Master PDF volume(s).
    Splits into volumes to stay under disk/memory limits.
    Returns list of volume info dicts, or total page count for single volume.
    """
    output_dir = os.path.dirname(output_path)
    volumes = []
    current_volume = fitz.open()
    current_size = 0
    volume_num = 1

    for doc_meta in documents:
        pdf_path = doc_meta.get("pdf_path")
        if not pdf_path:
            continue

        real_path = os.path.realpath(pdf_path)
        if not os.path.exists(real_path):
            continue

        file_size = os.path.getsize(real_path)

        # Skip extremely large single files to avoid memory issues
        if file_size > MAX_SINGLE_FILE:
            print(f"Skipping large file in master PDF ({file_size // (1024*1024)} MB): {os.path.basename(real_path)}")
            continue

        # If adding this file would exceed volume limit, save and start new volume
        if current_size > 0 and current_size + file_size > MAX_VOLUME_BYTES:
            vol_path = _volume_path(output_dir, volume_num)
            current_volume.save(vol_path)
            volumes.append({
                "path": vol_path,
                "filename": os.path.basename(vol_path),
                "pages": len(current_volume),
                "size": os.path.getsize(vol_path),
                "volume": volume_num,
            })
            current_volume.close()
            current_volume = fitz.open()
            current_size = 0
            volume_num += 1

        try:
            src = fitz.open(real_path)
            current_volume.insert_pdf(src)
            current_size += file_size
            src.close()
        except Exception as e:
            print(f"Warning: Could not merge {real_path}: {e}")

    # Save final volume
    if len(current_volume) > 0:
        if volume_num == 1 and len(volumes) == 0:
            # Single volume — use the original output path
            current_volume.save(output_path)
            total_pages = len(current_volume)
            current_volume.close()
            return total_pages
        else:
            vol_path = _volume_path(output_dir, volume_num)
            current_volume.save(vol_path)
            volumes.append({
                "path": vol_path,
                "filename": os.path.basename(vol_path),
                "pages": len(current_volume),
                "size": os.path.getsize(vol_path),
                "volume": volume_num,
            })

    current_volume.close()

    total_pages = sum(v["pages"] for v in volumes)
    print(f"Created {len(volumes)} volumes, {total_pages} total pages")
    return volumes


def _volume_path(output_dir, volume_num):
    return os.path.join(output_dir, f"Master_Bundle_Vol{volume_num}.pdf")
