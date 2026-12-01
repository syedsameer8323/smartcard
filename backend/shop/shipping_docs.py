"""Printable packing slips (A4) and shipping labels (4x6 in) for a seller's orders."""
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from rest_framework.views import APIView

from users.models import SellerProfile
from users.permissions import IsSeller

from .models import Order
from .refunds import item_net_shares
from .serializers import BusinessError

MAX_ORDERS = 50


def address_lines(order):
    street = ", ".join(x for x in [order.house_building, order.street, order.locality] if x) or order.address
    city = ", ".join(x for x in [order.city, order.state] if x)
    return [x for x in [street, f"{city} - {order.postal_code}".strip(" -") if city or order.postal_code else ""] if x]


def seller_lines(order, seller):
    return [i for i in order.items.all() if i.seller_id == seller.id and i.status != "cancelled"]


def cod_amount(order, seller):
    """Cash to collect for this seller's parcel, or None when the order is prepaid.

    Shipping is added only when this seller's parcel is the whole order (otherwise we can't say whose it is).
    """
    if order.payment_method != "cod" or order.payment_status in ("cod_collected", "paid"):
        return None
    live = [i for i in order.items.all() if i.status != "cancelled"]
    shares = item_net_shares(order, live)
    mine = sum((shares.get(i.id, Decimal("0.00")) for i in live if i.seller_id == seller.id), Decimal("0.00"))
    if all(i.seller_id == seller.id for i in live):
        mine += order.shipping_fee or Decimal("0.00")
    return mine


def money(v):
    return f"Rs. {Decimal(v):,.2f}"


def load_orders(seller, raw_ids):
    try:
        ids = [int(x) for x in str(raw_ids or "").split(",") if x.strip()]
    except ValueError:
        raise BusinessError("Orders must be a comma-separated list of order numbers.")
    if not ids:
        raise BusinessError("Choose at least one order.")
    if len(ids) > MAX_ORDERS:
        raise BusinessError(f"Print at most {MAX_ORDERS} orders at a time.")
    orders = Order.objects.filter(pk__in=ids, items__seller=seller).distinct().prefetch_related("items").order_by("pk")
    orders = [o for o in orders if seller_lines(o, seller)]
    if not orders:
        raise BusinessError("None of these orders have active items for you.")
    return orders


def build_packing_slips(orders, seller):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    profile = SellerProfile.objects.filter(user=seller).first()
    store = (profile.store_name if profile and profile.store_name else seller.name)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=9.5, leading=13)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title="Packing slips")
    story = []
    for n, order in enumerate(orders):
        if n:
            story.append(PageBreak())
        lines = seller_lines(order, seller)
        cod = cod_amount(order, seller)
        story += [Paragraph(f"Packing slip - {escape(store)}", styles["Title"]),
                  Paragraph(f"<b>Order:</b> {order.code} &nbsp;&nbsp; <b>Date:</b> {order.created_at.strftime('%d %b %Y')}", small), Spacer(1, 6)]
        ship = Paragraph("<b>Ship to</b><br/>" + escape(order.shipping_name) + "<br/>" + "<br/>".join(escape(x) for x in address_lines(order))
                         + f"<br/>Phone: {escape(order.phone)}", small)
        pay = Paragraph("<b>Payment</b><br/>" + (f"<font color='#b00020'><b>Cash on delivery: collect {money(cod)}</b></font>" if cod is not None else "Prepaid - nothing to collect"), small)
        t = Table([[ship, pay]], colWidths=[95 * mm, 75 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story += [t, Spacer(1, 10)]
        rows = [["Packed", "Item", "Qty"]] + [["[   ]", Paragraph(escape(i.name), small), str(i.quantity)] for i in lines]
        items = Table(rows, colWidths=[18 * mm, 130 * mm, 20 * mm], repeatRows=1)
        items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                   ("ALIGN", (2, 0), (2, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                   ("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        story += [items, Spacer(1, 12), Paragraph(f"Total items: {sum(i.quantity for i in lines)}. Check each item against the order before sealing the parcel.", small)]
    doc.build(story)
    return buf.getvalue()


def build_labels(orders, seller):
    from reportlab.graphics.barcode import code128
    from reportlab.lib.units import inch, mm
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import simpleSplit

    profile = SellerProfile.objects.filter(user=seller).first()
    store = (profile.store_name if profile and profile.store_name else seller.name)
    pickup = (profile.pickup_address if profile else "") or ""
    W, H = 4 * inch, 6 * inch
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    c.setTitle("Shipping labels")

    def wrap(text, x, y, width, font="Helvetica", size=10, lead=12):
        c.setFont(font, size)
        for line in simpleSplit(text, font, size, width):
            c.drawString(x, y, line)
            y -= lead
        return y

    for order in orders:
        lines = seller_lines(order, seller)
        cod = cod_amount(order, seller)
        m = 6 * mm
        c.setLineWidth(1.2)
        c.rect(m / 2, m / 2, W - m, H - m)
        y = H - m - 4
        c.setFont("Helvetica-Bold", 9)
        c.drawString(m, y, "FROM")
        y = wrap(f"{store}" + (f", {pickup}" if pickup else ""), m, y - 12, W - 2 * m, size=9, lead=11)
        c.line(m / 2, y - 3, W - m / 2, y - 3)
        y -= 20
        c.setFont("Helvetica-Bold", 9)
        c.drawString(m, y, "SHIP TO")
        c.setFont("Helvetica-Bold", 14)
        c.drawString(m, y - 18, order.shipping_name[:34])
        y = wrap(", ".join(address_lines(order)), m, y - 34, W - 2 * m, size=11, lead=14)
        c.setFont("Helvetica", 11)
        c.drawString(m, y - 2, f"Phone: {order.phone}")
        c.setFont("Helvetica-Bold", 24)
        c.drawString(m, y - 32, order.postal_code or "")
        y -= 48
        c.line(m / 2, y, W - m / 2, y)
        if cod is not None:
            c.setFillGray(0)
            c.rect(m / 2, y - 34, W - m, 34, fill=1)
            c.setFillGray(1)
            c.setFont("Helvetica-Bold", 15)
            c.drawCentredString(W / 2, y - 23, f"COD: COLLECT {money(cod)}")
            c.setFillGray(0)
            y -= 34
        else:
            c.setFont("Helvetica-Bold", 14)
            c.drawCentredString(W / 2, y - 22, "PREPAID")
            y -= 34
        c.line(m / 2, y, W - m / 2, y)
        c.setFont("Helvetica", 10)
        c.drawString(m, y - 16, f"Order {order.code}")
        c.drawRightString(W - m, y - 16, f"{sum(i.quantity for i in lines)} item(s)")
        bar = code128.Code128(order.code, barHeight=16 * mm, barWidth=0.38 * mm)
        bar.drawOn(c, max(m, (W - bar.width) / 2), m + 6)
        c.setFont("Helvetica", 8)
        c.drawCentredString(W / 2, m - 1, order.code)
        c.showPage()
    c.save()
    return buf.getvalue()


class _DocView(APIView):
    permission_classes = [IsSeller]
    builder = None
    filename = "document"

    def get(self, request):
        orders = load_orders(request.user, request.query_params.get("orders"))
        try:
            pdf = type(self).builder(orders, request.user)
        except ImportError:
            raise BusinessError("Printing isn't available right now. Please try again later.")
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{self.filename}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class PackingSlipView(_DocView):
    builder = staticmethod(build_packing_slips)
    filename = "packing-slips"


class ShippingLabelView(_DocView):
    builder = staticmethod(build_labels)
    filename = "shipping-labels"
