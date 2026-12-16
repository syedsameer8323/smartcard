"""One place that builds and sends every SmartCart email.

    send_email("ria@example.com", "Your refund was approved",
               heading="Your refund is on its way", name="Ria", paragraphs=["..."],
               details=[("Order", "SC-000123")], button=("View my orders", "/orders"))

* Every email has an HTML version (SmartCart logo, brand colours, button) and a plain-text version, so it still
  reads well in clients that block images or HTML.
* `button` may be a full URL or a path inside the website (it is prefixed with FRONTEND_URL).
* sync=True  (default): sends now and raises if the mail server fails. Use it where the person must know (sign-in codes).
* sync=False: sends in a background thread so the page that triggered it stays fast, and never raises. Used for
  notifications, because a mail problem must never undo a payment, an approval or a delivery.
"""
import logging
import threading
from datetime import datetime

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)

TONES = {   # badge / note colours
    "info": {"bg": "#EEF2FF", "fg": "#3730A3", "bar": "#6366F1", "note_bg": "#EEF2FF", "note_fg": "#312E81"},
    "success": {"bg": "#DCFCE7", "fg": "#166534", "bar": "#22C55E", "note_bg": "#F0FDF4", "note_fg": "#14532D"},
    "warning": {"bg": "#FEF3C7", "fg": "#92400E", "bar": "#F59E0B", "note_bg": "#FFFBEB", "note_fg": "#78350F"},
    "action": {"bg": "#FFEDD5", "fg": "#9A3412", "bar": "#F97316", "note_bg": "#FFF7ED", "note_fg": "#7C2D12"},
    "danger": {"bg": "#FEE2E2", "fg": "#991B1B", "bar": "#EF4444", "note_bg": "#FEF2F2", "note_fg": "#7F1D1D"},
}


def _is_local(url):
    host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local") or host.startswith(("192.168.", "10."))


def secure(url):
    """Public links must be https (an http link often opens nothing on a phone). Local addresses are left alone."""
    url = str(url or "").strip()
    if url.startswith("http://") and not _is_local(url):
        return "https://" + url[len("http://"):]
    return url


def site_url():
    return secure(str(getattr(settings, "FRONTEND_URL", "")).split(",")[0]).rstrip("/")


def logo_url():
    """Public address of the logo image. Mail apps download it from here, so it must be reachable from the internet."""
    return secure(getattr(settings, "EMAIL_LOGO_URL", "")) or f"{site_url()}/email-logo.png"


def absolute(link):
    link = str(link or "")
    if not link:
        return ""
    return secure(link) if link.startswith(("http://", "https://")) else f"{site_url()}/{link.lstrip('/')}"


def money(value):
    return f"₹{float(value):,.2f}"


def build_message(to, subject, *, heading, name="", paragraphs=(), badge="", tone="info", details=None, items=None, items_title="",
                  totals=None, code="", code_label="", button=None, note="", note_tone="info", preheader="", signoff="", footer_reason=""):
    """Return an EmailMultiAlternatives (text + HTML) ready to send."""
    recipients = [to] if isinstance(to, str) else list(to)
    paragraphs = [p for p in paragraphs if p]
    button_label, button_link = button if button else ("", "")
    button_url = absolute(button_link)
    tone_colors = TONES.get(tone, TONES["info"])
    note_colors = TONES.get(note_tone, TONES["info"])
    support_url = absolute("/support")
    context = {
        "subject": subject, "heading": heading, "name": name, "paragraphs": paragraphs, "badge": badge,
        "tone": tone_colors, "details": details or [], "items": items or [], "items_title": items_title, "totals": totals or [],
        "code": code, "code_label": code_label, "button_label": button_label, "button_url": button_url, "note": note,
        "note_tone": {"bg": note_colors["note_bg"], "fg": note_colors["note_fg"], "bar": note_colors["bar"]},
        "preheader": preheader or (paragraphs[0] if paragraphs else heading), "signoff": signoff,
        "footer_reason": footer_reason or "You are receiving this email because of activity on your SmartCart account.",
        "site_url": site_url(), "logo_url": logo_url(), "support_url": support_url,
        "support_email": getattr(settings, "SUPPORT_EMAIL", ""), "year": datetime.now().year,
    }
    html = render_to_string("emails/base.html", context)

    lines = [f"Hi {name}," if name else "", "", heading, ""]
    lines += [p + "\n" for p in paragraphs]
    if code:
        lines += [f"{code_label or 'Your code'}: {code}", ""]
    for label, value in details or []:
        lines.append(f"{label}: {value}")
    if details:
        lines.append("")
    if items:
        lines.append((items_title or "Items") + ":")
        lines += [f"- {n} x {q}: {p}" for n, q, p in items]
        lines.append("")
    for label, value, _strong in totals or []:
        lines.append(f"{label}: {value}")
    if totals:
        lines.append("")
    if note:
        lines += [note, ""]
    if button_url:
        lines += [f"{button_label}: {button_url}", ""]
    lines += [signoff or "Thank you for shopping with SmartCart.", "The SmartCart Team", "", f"Need help? {support_url}"]
    text = "\n".join(lines).strip() + "\n"

    message = EmailMultiAlternatives(subject=subject, body=text, from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None), to=recipients)
    message.attach_alternative(html, "text/html")
    return message


def _send_now(message, fail_silently):
    try:
        return message.send(fail_silently=False) == 1
    except Exception:  # noqa: BLE001
        logger.exception("Could not send email %r to %s", message.subject, message.to)
        if not fail_silently:
            raise
        return False


def send_email(to, subject, *, sync=True, **content):
    """Build and send one email. See the module docstring. Returns True when handed to the mail server."""
    recipients = [to] if isinstance(to, str) else [t for t in to if t]
    if not recipients or not recipients[0]:
        logger.warning("Skipping email %r: no recipient", subject)
        return False
    if sync:
        return _send_now(build_message(recipients, subject, **content), fail_silently=False)
    try:
        message = build_message(recipients, subject, **content)   # built here, so a template error shows up in the logs at once
    except Exception:  # noqa: BLE001
        logger.exception("Could not build email %r", subject)
        return False
    if getattr(settings, "EMAIL_ASYNC", False):
        threading.Thread(target=_send_now, args=(message, True), daemon=True, name="smartcart-email").start()
        return True
    return _send_now(message, fail_silently=True)


def run_in_background(fn, *args):
    """Run fn(*args) in a background thread (production) or right away (tests). Used for emails that must record
    that they were sent, so the page that triggered them does not wait for the mail server."""
    if not getattr(settings, "EMAIL_ASYNC", False):
        return fn(*args)

    def runner():
        from django.db import connections
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            logger.exception("Background email job failed")
        finally:
            connections.close_all()   # this thread opened its own database connection

    threading.Thread(target=runner, daemon=True, name="smartcart-email-job").start()
    return None
