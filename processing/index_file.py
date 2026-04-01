"""Generate the P-number index file as Excel."""

import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


def create_index_excel(documents, output_path):
    """
    Create an Excel index file with columns:
    P-Number | Date | Filename | Sender | Recipient | Subject | Pages | Page Range
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "P-Number Index"

    # Styles
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="2563EB", end_color="2563EB", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style="thin", color="D1D5DB"),
        right=Side(style="thin", color="D1D5DB"),
        top=Side(style="thin", color="D1D5DB"),
        bottom=Side(style="thin", color="D1D5DB"),
    )
    cell_font = Font(name="Calibri", size=10)
    p_num_font = Font(name="Consolas", size=10, bold=True, color="2563EB")
    date_align = Alignment(horizontal="center", vertical="center")
    page_align = Alignment(horizontal="center", vertical="center")

    # Headers
    headers = [
        "P-Number", "Date", "Filename", "Sender",
        "Recipient", "Subject", "Pages", "Page Range"
    ]
    col_widths = [12, 14, 18, 30, 30, 35, 8, 16]

    for col, (header, width) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border
        ws.column_dimensions[chr(64 + col)].width = width

    # Data rows
    for i, doc in enumerate(documents, 2):
        row_data = [
            doc.get("p_number", ""),
            doc.get("date_str", "not available"),
            doc.get("filename", ""),
            doc.get("sender", "not available"),
            doc.get("recipient", "not available"),
            doc.get("subject", "not available"),
            doc.get("page_count", 0),
            doc.get("page_range", ""),
        ]

        for col, value in enumerate(row_data, 1):
            cell = ws.cell(row=i, column=col, value=value)
            cell.font = cell_font
            cell.border = thin_border

            if col == 1:  # P-Number
                cell.font = p_num_font
                cell.alignment = date_align
            elif col == 2:  # Date
                cell.alignment = date_align
            elif col in (7, 8):  # Pages, Page Range
                cell.alignment = page_align

        # Alternate row shading
        if i % 2 == 0:
            fill = PatternFill(start_color="F3F4F6", end_color="F3F4F6", fill_type="solid")
            for col in range(1, len(headers) + 1):
                ws.cell(row=i, column=col).fill = fill

    # Freeze header row
    ws.freeze_panes = "A2"

    # Auto-filter
    ws.auto_filter.ref = f"A1:H{len(documents) + 1}"

    wb.save(output_path)
    return output_path
