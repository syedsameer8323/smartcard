"""Write sample SmartCart emails as HTML files so you can open them in a browser, or send them to yourself.

    python manage.py preview_emails                       # writes email_previews/*.html
    python manage.py preview_emails --send you@mail.com   # also sends every sample to that address
"""
from pathlib import Path

from django.core.management.base import BaseCommand

from config.mailer import build_message, money


def samples():
    return {
        "sign_in_code": dict(subject="Your SmartCart sign-in verification code", heading="Your sign-in code", name="Sameer", badge="Security", tone="info",
                             code="482913", code_label="Verification code",
                             paragraphs=["Use this code to finish signing in to SmartCart.", "It expires in 5 minutes and can be used only once."],
                             note="Do not share this code with anyone.", note_tone="warning"),
        "order_placed": dict(subject="Your SmartCart order has been placed", heading="Thank you, we have your order", name="Sameer", badge="Order placed",
                             tone="success", paragraphs=["We have received your order and will keep you posted at every step."],
                             details=[("Order ID", "SC-000128"), ("Payment", "Paid"), ("Delivering to", "Sameer")],
                             items=[("Wireless Earbuds", 1, money(1499)), ("Phone Case", 2, money(398))], items_title="Items in this order",
                             totals=[("Subtotal", money(1897), False), ("Shipping", money(49), False), ("Total", money(1946), True)],
                             button=("View my order", "/orders")),
        "refund_approved": dict(subject="Your refund was approved - SmartCart", heading="Your refund was approved", name="Sameer", badge="Refund", tone="success",
                                paragraphs=["₹1,499.00 for order SC-000128 is on its way to your original payment method."],
                                note="Refunds usually reach your account within 5-7 business days after they are sent.", note_tone="success",
                                button=("View my orders", "/orders")),
        "action_needed": dict(subject="Where should we send your refund? - SmartCart", heading="Where should we send your refund?", name="Sameer",
                              badge="Action needed", tone="action", paragraphs=["Your return for Phone Case is complete. Add your UPI ID or bank details so we can send ₹199.00."],
                              note="We can't send your money until you add your UPI ID or bank details under Returns.", note_tone="action",
                              button=("Add refund details", "/returns")),
        "admin_alert": dict(subject="Online refund to approve - SmartCart", heading="Online refund to approve", name="Admin", badge="Needs approval", tone="action",
                            paragraphs=["Refund ₹1,499.00 for order SC-000128 (Wireless Earbuds x1) is waiting for your approval."],
                            button=("Approve refunds", "/admin/payments"), footer_reason="You are receiving this email because you are a SmartCart administrator."),
    }


class Command(BaseCommand):
    help = "Write sample emails to ./email_previews (and optionally send them)."

    def add_arguments(self, parser):
        parser.add_argument("--send", metavar="EMAIL", help="also send every sample to this address")

    def handle(self, *args, **options):
        out = Path("email_previews")
        out.mkdir(exist_ok=True)
        for name, content in samples().items():
            subject = content.pop("subject")
            message = build_message("preview@example.com", subject, **content)
            html = message.alternatives[0][0]
            (out / f"{name}.html").write_text(html, encoding="utf-8")
            if options.get("send"):
                message.to = [options["send"]]
                message.send()
            self.stdout.write(f"wrote {out / (name + '.html')}")
        self.stdout.write(self.style.SUCCESS("Open the files in a browser. Logo comes from EMAIL_LOGO_URL / FRONTEND_URL."))
