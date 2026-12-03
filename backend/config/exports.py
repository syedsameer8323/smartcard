"""One place that turns a table (header + rows) into a CSV, Excel (.xlsx) or PDF download.

Views call export_response(request, name, header, rows). The format comes from ?file_format=csv|xlsx|pdf
(not ?format=, because Django REST Framework reserves that name for its own renderers).
"""
import csv
import re
from datetime import datetime
from decimal import Decimal
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone

PDF_MAX_ROWS = 2000      # a PDF with tens of thousands of rows is unreadable; Excel/CSV carry the full data
XLSX_MAX_ROWS = 100000
FORMATS = ("csv", "xlsx", "pdf")
_DECIMAL_TEXT = re.compile(r"^-?\d+\.\d+$")  # "499.00" -> a real number in Excel. Plain digits (PIN codes, order numbers) stay text.


def wanted_format(request):
    fmt = str(request.query_params.get("file_format", "csv")).strip().lower()
    return fmt if fmt in FORMATS else "csv"


def safe_text(value):
    """Stop spreadsheet formula injection: a cell starting with = + - @ would run as a formula in Excel."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _cell(value):
    """Value for an Excel cell: numbers stay numbers, text is made safe."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float, Decimal)):
        return value
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if timezone.is_aware(value) else value.strftime("%Y-%m-%d %H:%M")
    text = str(value)
    if _DECIMAL_TEXT.match(text):
        return float(text)
    return safe_text(text)


def _plain(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if timezone.is_aware(value) else value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def csv_download(name, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    response.write("\ufeff")  # lets Excel read non-ASCII characters correctly
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_text(_plain(c)) if isinstance(c, str) else _plain(c) for c in row])
    return response


def xlsx_download(name, header, rows, title=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]\*\?/\\:]", " ", (title or name))[:31] or "Report"
    ws.append([str(h) for h in header])
    widths = [len(str(h)) for h in header]
    for n, row in enumerate(rows):
        if n >= XLSX_MAX_ROWS:
            break
        cells = [_cell(c) for c in row]
        ws.append(cells)
        for i, c in enumerate(cells[: len(widths)]):
            widths[i] = max(widths[i], min(len(str(c)), 60))
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, float) or isinstance(cell.value, Decimal):
                cell.number_format = "#,##0.00"
    head_fill = PatternFill("solid", start_color="1F2937")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head_fill
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(w + 2, 10), 50)
    buf = BytesIO()
    wb.save(buf)
    response = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{name}.xlsx"'
    return response


def pdf_download(name, header, rows, title=None):
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    def latin(text):
        # The built-in PDF fonts only cover Latin-1; swap the rupee sign and drop anything else they cannot draw.
        return str(text).replace("\u20b9", "Rs. ").encode("latin-1", "replace").decode("latin-1")

    data_rows = []
    total = 0
    for row in rows:
        total += 1
        if len(data_rows) < PDF_MAX_ROWS:
            data_rows.append([_plain(c) for c in row])

    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle("cell", parent=styles["Normal"], fontSize=7, leading=8.5)
    head_style = ParagraphStyle("head", parent=cell_style, textColor=colors.white, fontName="Helvetica-Bold")
    page = landscape(A4)
    buf = BytesIO()
    heading = title or name.replace("-", " ").title()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=heading, author="SmartCart")
    story = [Paragraph(escape(latin(heading)), styles["Title"]),
             Paragraph(f"Generated {timezone.localtime().strftime('%d %b %Y, %H:%M')} &middot; {total} row{'s' if total != 1 else ''}", styles["Normal"]),
             Spacer(1, 6)]
    if total > len(data_rows):
        story.append(Paragraph(f"Showing the first {len(data_rows)} rows. Download the Excel or CSV version for all {total}.", styles["Italic"]))
        story.append(Spacer(1, 4))

    if not data_rows:
        story.append(Paragraph("No data for this report.", styles["Normal"]))
    else:
        # Wider columns for longer content, within the page width.
        sample = data_rows[:200]
        weights = [max(len(str(h)), *(len(r[i]) for r in sample if i < len(r))) if sample else len(str(h)) for i, h in enumerate(header)]
        weights = [min(max(w, 5), 40) for w in weights]
        usable = page[0] - 24 * mm
        widths = [usable * w / sum(weights) for w in weights]
        table_data = [[Paragraph(escape(latin(h)), head_style) for h in header]]
        for r in data_rows:
            table_data.append([Paragraph(escape(latin(c)), cell_style) for c in r])
        table = Table(table_data, colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D1D5DB")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]))
        story.append(table)

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(page[0] - 12 * mm, 7 * mm, f"SmartCart  |  page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
    return response


def export_response(request, name, header, rows, title=None):
    """Download `rows` in the format the client asked for (default CSV)."""
    fmt = wanted_format(request)
    if fmt == "xlsx":
        return xlsx_download(name, header, rows, title)
    if fmt == "pdf":
        return pdf_download(name, header, rows, title)
    return csv_download(name, header, rows)
