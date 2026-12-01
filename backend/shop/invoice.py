"""Tax invoice PDF for a customer's order."""
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.views import APIView

from adminpanel.models import PlatformSetting
from users.permissions import IsCustomer

from .models import Order
from .serializers import BusinessError

CENT = Decimal("0.01")
STORE_NAME = "SmartCart"


PAYMENT_LABELS = {"cod": "Cash on delivery", "razorpay": "Online (Razorpay)", "upi_qr": "UPI QR"}


def money(value):
    # Plain "Rs." because the built-in PDF fonts have no rupee glyph.
    return f"Rs. {Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP):,.2f}"


def invoice_lines(order):
    """Items that were actually sold (cancelled lines are not invoiced)."""
    return [i for i in order.items.all() if i.status != "cancelled"]


def gst_portion(amount, rate):
    """Prices already include GST, so the tax part of `amount` is amount * rate / (100 + rate)."""
    if not rate or rate <= 0:
        return Decimal("0.00")
    return (Decimal(amount) * rate / (Decimal(100) + rate)).quantize(CENT, rounding=ROUND_HALF_UP)


def build_invoice_pdf(order):
    """Return the invoice as PDF bytes. Imported lazily so the app still starts if reportlab is missing."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    rate = PlatformSetting.load().gst_percent
    lines = invoice_lines(order)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=9, leading=12)
    right = ParagraphStyle("right", parent=small, alignment=2)
    title = ParagraphStyle("title", parent=styles["Title"], alignment=0, fontSize=22, spaceAfter=2)

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Invoice INV-{order.pk:06d}", author=STORE_NAME)
    story = [Paragraph(STORE_NAME, title), Paragraph("Tax invoice", styles["Heading3"]), Spacer(1, 4)]

    placed = order.created_at.strftime("%d %b %Y")
    addr = ", ".join(x for x in [order.house_building, order.street, order.locality, order.city, order.state, order.postal_code] if x) \
        or ", ".join(x for x in [order.address, order.city, order.postal_code] if x)
    meta = Table([[Paragraph(f"<b>Invoice no:</b> INV-{order.pk:06d}<br/><b>Order:</b> {order.code}<br/><b>Date:</b> {placed}<br/>"
                             f"<b>Payment:</b> {escape(PAYMENT_LABELS.get(order.payment_method, order.payment_method))}", small),
                   Paragraph(f"<b>Billed / shipped to</b><br/>{escape(order.shipping_name)}<br/>{escape(addr)}<br/>Phone: {escape(order.phone)}", small)]],
                 colWidths=[85 * mm, 85 * mm])
    meta.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [meta, Spacer(1, 10)]

    rows = [["#", "Item", "Qty", "Unit price", "Amount"]]
    for n, item in enumerate(lines, 1):
        rows.append([str(n), Paragraph(escape(item.name), small), str(item.quantity), money(item.price), money(item.price * item.quantity)])
    table = Table(rows, colWidths=[9 * mm, 85 * mm, 14 * mm, 31 * mm, 31 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (2, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.grey), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [table, Spacer(1, 10)]

    items_total = sum((i.price * i.quantity for i in lines), Decimal("0.00"))
    totals = [["Subtotal", money(items_total)]]
    if order.discount_amount:
        totals.append([f"Discount{f' ({order.coupon_code})' if order.coupon_code else ''}", "- " + money(order.discount_amount)])
    if order.shipping_fee:
        totals.append(["Shipping", money(order.shipping_fee)])
    grand = order.total if len(lines) == order.items.count() else max(Decimal("0.00"), items_total - order.discount_amount + order.shipping_fee)
    totals.append(["Total paid" if order.payment_status in ("paid", "cod_collected") else "Total payable", money(grand)])
    tax = gst_portion(grand - order.shipping_fee, rate) if rate else Decimal("0.00")
    if rate:
        totals.append([f"Includes GST @ {rate.normalize():f}%", money(tax)])
    t = Table(totals, colWidths=[130 * mm, 40 * mm], hAlign="RIGHT")
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                           ("FONTNAME", (0, len(totals) - (2 if rate else 1)), (-1, len(totals) - (2 if rate else 1)), "Helvetica-Bold")]))
    story += [t, Spacer(1, 16),
              Paragraph("Prices include applicable taxes. This is a computer-generated invoice and needs no signature.", small),
              Paragraph(f"Thank you for shopping with {STORE_NAME}!", right)]
    doc.build(story)
    return buf.getvalue()


class InvoiceView(APIView):
    """GET /api/orders/<id>/invoice/ -> PDF. Only the order's owner can download it."""

    permission_classes = [IsCustomer]

    def get(self, request, pk):
        order = get_object_or_404(Order.objects.prefetch_related("items"), pk=pk, user=request.user)
        if not invoice_lines(order):
            raise BusinessError("This order was cancelled, so there is no invoice.")
        try:
            pdf = build_invoice_pdf(order)
        except ImportError:
            raise BusinessError("Invoices are not available right now. Please try again later.")
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="invoice-{order.code}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response
