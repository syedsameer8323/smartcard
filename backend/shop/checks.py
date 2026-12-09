import os

from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def payments_are_wired_up(app_configs, **kwargs):
    """`manage.py check --deploy` reminds you about the payment settings that lose money when forgotten."""
    found = []
    key = os.environ.get("RAZORPAY_KEY_ID", "")
    if key and not os.environ.get("RAZORPAY_WEBHOOK_SECRET"):
        found.append(Warning("RAZORPAY_WEBHOOK_SECRET is not set.",
                             hint="Without it payments made after the customer closes the page are never confirmed. See docs/PAYMENTS_GO_LIVE.md.", id="shop.W001"))
    if key.startswith("rzp_live_") and not os.environ.get("JOBS_TOKEN") and not os.environ.get("JOBS_SCHEDULER_CONFIGURED"):
        found.append(Warning("Live payments are on but no scheduler is declared.",
                             hint="Run `python manage.py run_jobs` every 5 minutes (render.yaml does this) or set JOBS_TOKEN and ping /api/internal/run-jobs/.", id="shop.W002"))
    return found
