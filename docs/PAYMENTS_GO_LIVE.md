# Payments, refunds and background jobs: setup and go-live

## 1. Webhook (so payments are confirmed even if the customer closes the page)

1. Pick a long random secret, for example: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. On Render, add it to your backend as `RAZORPAY_WEBHOOK_SECRET`, then redeploy.
3. Razorpay Dashboard -> Settings -> Webhooks -> Add new webhook:
   - **URL:** `https://YOUR-BACKEND.onrender.com/api/payments/razorpay/webhook/`
   - **Secret:** the same value as above
   - **Active events:** `payment.captured`, `payment.failed`, `order.paid`, `refund.processed`, `refund.failed`
   - Do this once in **Test mode** and once in **Live mode** (they are separate in Razorpay).
4. Razorpay Dashboard -> Settings -> Payment capture: set **Automatic capture** so payments are captured, not just authorised.
5. Admin -> Payments: the **Payment health** panel should show *Webhook: Set* and, after a test payment, a recent "last event".

## 2. Background jobs (abandoned orders, refund retries, courier confirmations, cleanup)

The job runner is `python manage.py run_jobs`. Run it **every minute** if you can (every 5 minutes at the slowest): with the 5-minute payment window, a slower schedule means unpaid orders hold their stock longer.

- **Render paid plan:** `render.yaml` already defines a cron job for it.
- **Free plan:** set `JOBS_TOKEN` on the backend (any long random string), then create a free job at cron-job.org (or similar):
  `POST https://YOUR-BACKEND/api/internal/run-jobs/` with header `X-Jobs-Token: <the same value>`, every 5 minutes.

Admin -> Payments -> Payment health lists each job and when it last ran. If it says "never run", the scheduler is not set up.

What the jobs do:
| Job | What it does |
|---|---|
| Cancel unpaid orders | Online orders (card, UPI, netbanking) still unpaid after 5 minutes are cancelled; UPI QR orders get 20 minutes (Razorpay QR links cannot expire sooner than about 15). Stock and coupon go back. Razorpay is asked first, so a paid order is never cancelled. The job runs on your schedule, so cancellation happens within 5 minutes plus one scheduler interval. |
| Send refunds | Sends queued refunds and retries failed ones (after 2 min, 10 min, 1 h, 6 h, 24 h). After 6 failed tries an admin is alerted. |
| Courier confirmations | Completes courier deliveries the customer never answered after 3 days. |
| Cleanup | Deletes old GPS pings and expired login tokens. |

## 3. What changed in how money is handled

- **Cancelling never waits for Razorpay.** The refund is saved with the cancellation and sent right after; if Razorpay is down it is retried. A refund can be delayed but not lost, and cannot be sent twice (every request carries our own reference and is checked first).
- **Money that arrives for an already-cancelled or expired order is refunded automatically** and the customer and admins are told.
- **One function confirms payments** for the browser, the QR check and the webhook, so all three behave the same.
- **Commission is saved on each order item**, so changing a seller's rate only affects new orders.

## 4. Before you switch to Live keys: checklist

1. Webhook set up in **Live** mode with the live secret; Payment health shows no problems.
2. Scheduler running (Payment health shows recent job runs).
3. Place a real order of a small amount (for example Rs 10) with UPI and with a card:
   - it becomes *Paid* by itself even if you close the page straight after paying,
   - cancel it, and check that the refund reaches your bank (Razorpay shows `refund.processed`).
4. Start a payment, abandon it, wait about 6 minutes (with a 1-minute scheduler): the order should cancel itself and the stock return.
5. Test Mode refunds are **simulated**. In Live mode a refund that Razorpay refuses shows up under *Needs attention*.
6. Rotate any key that was ever in a shared zip or repository.

## 5. Failed deliveries and returns to the seller

- A rider who cannot hand a parcel over taps **I couldn't deliver this parcel** and picks a reason (customer not available, wrong address, refused, can't pay the cash, phone unreachable, other).
- The customer and admins are told. In **Admin -> Delivery -> Ready for pickup** you choose **Try again** (new delivery code, same or another rider; allowed twice in total) or **Return to seller**.
- If nobody decides, the scheduler returns the parcel automatically: 24 hours after the last allowed try, or 48 hours after any failed try.
- When the seller taps **I received this parcel back** (or you confirm for them) the order items are cancelled, stock goes back on sale, and a prepaid order is refunded automatically. Cash-on-delivery orders have nothing to refund.
- The rider is still paid for the trip, and returned parcels (rider and courier cost) appear in **Delivery -> Economics** so the real cost of failed deliveries is visible.
- A courier that brings a parcel back: use **Courier is returning it** in the Couriers tab, then confirm it arrived.

## 6. Cash-on-delivery refunds

SmartCart collects the cash, so SmartCart pays COD refunds back. There is no gateway involved.

1. The customer asks for a return; the seller approves, receives and completes it as before.
2. A refund appears as **waiting for details**. The customer is asked for a UPI ID or bank account on **My returns** (they can also add it earlier).
3. Once details are in, it shows in **Admin -> Payments -> Cash-on-delivery refunds to pay**. Pay the customer by UPI or bank transfer yourself, then click **Mark as paid** and enter the transfer reference. The customer is told.
4. If a customer has not given details after 2 days they get one reminder.
5. Only full admins see the real UPI/bank details; everyone else sees them masked (for example `A/C ****9012`).

For step-by-step setup, free hosting, and how to test everything on your own computer, read `docs/SETUP_AND_TESTING.md`.
