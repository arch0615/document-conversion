"""Generate the P-number index file as Excel — matching client spec format."""

import os
import re
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


def format_date_ddmmyyyy(date_str):
    """Convert date from DD/MM/YYYY to DDMMYYYY format as per client spec."""
    if not date_str or date_str == "not available":
        return "not available"
    # Remove slashes: 02/12/2005 -> 02122005
    cleaned = date_str.replace("/", "")
    if len(cleaned) == 8 and cleaned.isdigit():
        return cleaned
    return date_str


def create_index_excel(documents, output_path):
    """
    Create an Excel index file matching client spec:
    P-Number | Date (DDMMYYYY) | Page Range in Master PDF

    Example:
    P0001  12032015  pages 1-3
    P0002  14032015  page 4
    """
    wb = Workbook()

    # ─── Sheet 1: Client Spec Format (simple) ───
    ws1 = wb.active
    ws1.title = "P-Number Index"

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="D1D5DB"),
        right=Side(style="thin", color="D1D5DB"),
        top=Side(style="thin", color="D1D5DB"),
        bottom=Side(style="thin", color="D1D5DB"),
    )
    cell_font = Font(name="Calibri", size=11)
    p_font = Font(name="Consolas", size=11, bold=True, color="1F3864")

    # Headers per spec: P-number, Date, Page range, To, From, Subject, Language
    headers = ["P-Number", "Date", "Page Range", "From", "To", "Subject", "Language"]
    col_widths = [14, 16, 20, 30, 30, 35, 10]

    for col, (header, width) in enumerate(zip(headers, col_widths), 1):
        cell = ws1.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border
        ws1.column_dimensions[chr(64 + col)].width = width

    for i, doc in enumerate(documents, 2):
        date_val = format_date_ddmmyyyy(doc.get("date_str", doc.get("date", "not available")))
        page_range = doc.get("page_range", "")

        row = [
            doc.get("p_number", ""),
            date_val,
            page_range,
            doc.get("sender", "not available"),
            doc.get("recipient", "not available"),
            doc.get("subject", "not available"),
            doc.get("language", "not available"),
        ]

        for col, value in enumerate(row, 1):
            cell = ws1.cell(row=i, column=col, value=value)
            cell.font = p_font if col == 1 else cell_font
            cell.alignment = Alignment(horizontal="center", vertical="center") if col in (1, 2, 3, 7) else Alignment(vertical="center")
            cell.border = thin_border

        if i % 2 == 0:
            fill = PatternFill(start_color="F2F6FC", end_color="F2F6FC", fill_type="solid")
            for col in range(1, len(headers) + 1):
                ws1.cell(row=i, column=col).fill = fill

    ws1.freeze_panes = "A2"
    ws1.auto_filter.ref = f"A1:G{len(documents) + 1}"

    # ─── Sheet 2: Full Details ───
    ws2 = wb.create_sheet("Full Details")

    headers2 = ["P-Number", "Date", "Type", "Filename", "Sender", "Recipient", "Subject", "Pages", "Page Range"]
    col_widths2 = [14, 14, 8, 25, 30, 30, 35, 8, 18]

    for col, (header, width) in enumerate(zip(headers2, col_widths2), 1):
        cell = ws2.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border
        col_letter = chr(64 + col) if col <= 26 else chr(64 + col // 26) + chr(64 + col % 26)
        ws2.column_dimensions[col_letter].width = width

    for i, doc in enumerate(documents, 2):
        row_data = [
            doc.get("p_number", ""),
            doc.get("date_str", doc.get("date", "not available")),
            doc.get("type", "").upper(),
            doc.get("filename", ""),
            doc.get("sender", "not available"),
            doc.get("recipient", "not available"),
            doc.get("subject", "not available"),
            doc.get("page_count", 0),
            doc.get("page_range", ""),
        ]

        for col, value in enumerate(row_data, 1):
            cell = ws2.cell(row=i, column=col, value=value)
            cell.font = p_font if col == 1 else cell_font
            cell.border = thin_border
            if col in (2, 7, 8, 9):
                cell.alignment = Alignment(horizontal="center", vertical="center")

        if i % 2 == 0:
            fill = PatternFill(start_color="F2F6FC", end_color="F2F6FC", fill_type="solid")
            for col in range(1, len(headers2) + 1):
                ws2.cell(row=i, column=col).fill = fill

    ws2.freeze_panes = "A2"
    ws2.auto_filter.ref = f"A1:I{len(documents) + 1}"

    wb.save(output_path)
    return output_path
