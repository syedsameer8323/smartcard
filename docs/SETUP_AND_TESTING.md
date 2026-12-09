# SmartCart: setup, local testing, and how to know it all works

Everything here is free: Python, Node, SQLite (local database), Razorpay **Test Mode**, a free tunnel (optional),
cron-job.org (free scheduler), and Neon + Render free tiers for hosting. Razorpay charges fees only on real
(Live mode) payments.

---------------------------------------------------------------------------------------------------------------

## PART A: Run it on your computer

### A1. Backend (first time)

Open a terminal in the `backend` folder.

```powershell
python -m venv venv
venv\Scripts\activate                 # Mac/Linux: source venv/bin/activate
pip install -r requirements.txt       # if mysqlclient fails, run: pip install -r requirements.txt --no-deps  and install the rest, or delete the mysqlclient line (you do not need it)
```

Create `backend/.env` (copy `.env.example`) and set at least:

```env
SECRET_KEY=any-long-random-text
JWT_SECRET_KEY=another-long-random-text
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:5173
FRONTEND_URL=http://localhost:5173
DATABASE_URL=sqlite:///db.sqlite3          # a plain file, no database server needed

# Razorpay TEST keys: Razorpay dashboard -> switch to Test Mode -> Settings -> API Keys
RAZORPAY_KEY_ID=rzp_test_xxxxxxxx
RAZORPAY_KEY_SECRET=xxxxxxxx
RAZORPAY_WEBHOOK_SECRET=any-long-random-text     # you invent this; it just has to match wherever the webhook is sent from
JOBS_TOKEN=another-random-text                    # only needed if something calls the jobs URL
```

Then:

```powershell
python manage.py migrate
python manage.py create_admin          # asks for name, email, password
python manage.py seed_demo             # sample products (optional)
python manage.py runserver             # leave this running
```

### A2. Frontend (first time)

New terminal in the `frontend` folder:

```powershell
npm install
echo VITE_API_URL=http://localhost:8000/api > .env.local
npm run dev                            # open http://localhost:5173
```

### A3. The background jobs (third terminal)

```powershell
cd backend
venv\Scripts\activate
python manage.py run_jobs --loop 60    # runs every job once a minute, until you press Ctrl+C
```

This is your local "scheduler". Without it, unpaid orders are never cancelled and failed refunds are never retried.

### A4. Make the three kinds of account you need

1. **Admin**: the one you made with `create_admin`. Log in at `/login`.
2. **Seller**: register as a seller in the app, then approve it in Admin -> Sellers. Add a product with stock.
3. **Customer**: register a normal account (use a different email).
4. **Delivery partner**: Admin -> Delivery -> Partners -> add a partner, then log in as them.
   Set the seller's pickup location (Seller -> Deliveries) and the rider's working area so assignment works.

OTP emails: if email is not configured, the OTP is printed in the `runserver` terminal.

### A5. Razorpay test details (no real money)

| Method | What to use |
|---|---|
| Card | `4111 1111 1111 1111`, any future expiry, any 3-digit CVV, any name. OTP page: click "Success". |
| UPI (success) | `success@razorpay` |
| UPI (failure) | `failure@razorpay` |
| Netbanking | pick any bank, then press the Success or Failure button on the test page |

---------------------------------------------------------------------------------------------------------------

## PART B: The one command that says whether everything is wired up

```powershell
python manage.py check_payments_setup
```

It prints `[OK]`, `[WARN]` or `[FAIL]` for: Razorpay keys, webhook secret, migrations, a webhook received, background jobs
running, refunds needing attention, refunds waiting, and unpaid orders that should already have been cancelled.
**Goal: no `[FAIL]`.** (A `[WARN] No webhook received yet` is normal until you do test 3 below.)

The same information is shown in the app: **Admin -> Payments -> Payment health**. "All good" in green means the same thing.

---------------------------------------------------------------------------------------------------------------

## PART C: Testing the webhook on your computer

Razorpay cannot reach `localhost`, so use one of these.

**Option 1 (easiest, nothing to install): pretend to be Razorpay.**

```powershell
python manage.py simulate_webhook --event payment.captured --order ORD-000012
```

It signs a fake "payment received" message with your `RAZORPAY_WEBHOOK_SECRET` and delivers it the way Razorpay would.
Other events: `payment.failed`, and for refunds `--event refund.processed --refund-id rfnd_xxx` / `refund.failed`.

**Option 2 (real Razorpay messages to your laptop, still free):** install the free `cloudflared` tool and run
`cloudflared tunnel --url http://localhost:8000`. It prints a temporary `https://....trycloudflare.com` address. In Razorpay
(Test Mode) -> Settings -> Webhooks, add `https://THAT-ADDRESS/api/payments/razorpay/webhook/`, the same secret as in
`.env`, and events `payment.captured, payment.failed, order.paid, refund.processed, refund.failed`. The address changes
every time you restart the tunnel.

---------------------------------------------------------------------------------------------------------------

## PART D: The test list (do these in order; each says what you should see)

Use two browsers (or one normal + one private window) so you can be customer and admin/seller at once.

| # | Do this | You should see |
|---|---|---|
| 1 | Run `python manage.py check_payments_setup` | no `[FAIL]` lines |
| 2 | As customer, buy something and pay with UPI `success@razorpay` | Order is **Paid**. The seller gets "Payment confirmed" only now (not when the order was placed). Admin -> Payments lists it. |
| 3 | Place an online order, close the payment pop-up. Run `python manage.py simulate_webhook --event payment.captured --order ORD-xxxxxx`. Run the same command again. | First run: `HTTP 200: {"status": "paid"}` and the order becomes Paid. Second: `{"status": "duplicate"}`. This is the "customer paid then closed the page" case. |
| 4 | Place an online order and abandon the payment. Wait 6 minutes (with `run_jobs --loop 60` running). To go faster: `python manage.py shell` then `from shop.models import Order; from django.utils import timezone; from datetime import timedelta; Order.objects.filter(pk=ID).update(created_at=timezone.now()-timedelta(minutes=10))` and run `python manage.py run_jobs`. | The order is **cancelled**, the product's stock is back, the customer gets "Order cancelled". Seller never saw it. |
| 5 | Buy 2 different items in one order, pay online. Cancel **one** item as the customer (or seller). | Only that item's price is refunded. Admin -> Payments -> Payment health -> **Recent refunds** shows one refund for that amount. Cancel the other item: a second refund. |
| 6 | Cancel a fully paid online order as admin (Orders -> order -> Cancel). | A refund appears under Recent refunds as **Sent**, marked "Test mode: simulated" if Razorpay would not process it in test mode. **Refunds waiting stays 0**, because the refund goes out a moment after the cancel. |
| 7 | **Late payment:** do test 4 so an order is cancelled, then run `simulate_webhook --event payment.captured --order ORD-xxxxxx` for it. | `{"status": "refunded_late"}`. A refund of kind "payment received for a cancelled order" appears; the customer is told; admins get a notification. Nothing is lost. |
| 8 | **Refund retry:** put a wrong `RAZORPAY_KEY_SECRET` in `.env`, restart the server, cancel a paid order, then put the right one back and restart. | The refund shows "Failed, will retry" (the cancellation itself still worked). Within a few minutes `run_jobs` sends it, or press **Retry** in Payment health. |
| 9 | As admin, change a seller's commission rate (Sellers). Look at an order delivered *before* the change. | Old orders keep their old commission; only new orders use the new rate. |
| 10 | **Failed delivery:** assign a rider, start the delivery, and as the rider tap "I couldn't deliver this parcel". As admin choose **Try again** (new delivery code) or **Return to seller**. As the seller open **Returns** and tap "I received this parcel back". | Seller -> Returns shows **Parcels coming back to you**. After confirming: items cancelled, stock restored, paid orders refunded automatically (see Recent refunds). |
| 11 | **COD return:** deliver a cash-on-delivery order. As the customer request a return. As the seller approve, mark received, complete. As the customer open Returns and add a UPI ID (`name@okhdfc`). As admin open Payments -> **Cash-on-delivery refunds to pay** and click Mark as paid with any reference. | Customer is told their refund was sent. The seller never pays it. |
| 12 | Run the automated tests (below) | `OK` |

### Automated tests

```powershell
cd backend
python manage.py test shop.tests_payment_safety delivery.tests_failed_delivery delivery.tests_central
python manage.py test shop delivery adminpanel          # everything (takes several minutes)
```

---------------------------------------------------------------------------------------------------------------

## PART E: Free hosting for the real site

### E1. What runs where

| Part | Free service | Note |
|---|---|---|
| Frontend | Render Static Site (or Netlify / Vercel) | build command `npm run build`, publish folder `dist`, env `VITE_API_URL=https://YOUR-BACKEND/api` |
| Backend | Render Web Service (free) | `render.yaml` in this repo shows the settings. Use `backend/build.sh` as the build command. It sleeps after 15 minutes without traffic. |
| Database | Neon (free) | put its connection string in `DATABASE_URL`. Create the Neon project in the same region as the Render service (for example both Singapore). |
| Scheduler | cron-job.org (free) | next section |

### E2. The free scheduler (also keeps the free backend awake)

1. On Render, add the environment variable `JOBS_TOKEN` (any long random text) to the backend. Redeploy.
2. Create a free account at cron-job.org -> **Create cronjob**:
   - URL: `https://YOUR-BACKEND.onrender.com/api/internal/run-jobs/`
   - Schedule: **every 1 minute**
   - Advanced -> Request method **POST**, and add header `X-Jobs-Token` = your JOBS_TOKEN value
3. Check: Admin -> Payments -> Payment health should list each job with "just now" / "1 min ago".

(For a **public** GitHub repository you can use the included `.github/workflows/jobs.yml` instead: add secrets `BACKEND_URL`
and `JOBS_TOKEN`. GitHub's fastest schedule is every 5 minutes, and private repositories would run out of free minutes.)

### E3. Webhook on the real server

Follow section 1 of `docs/PAYMENTS_GO_LIVE.md`: same secret on Render and in the Razorpay dashboard, URL
`https://YOUR-BACKEND.onrender.com/api/payments/razorpay/webhook/`, and the five events. Test Mode and Live Mode have
**separate** webhook settings in Razorpay: set both up.

### E4. Is production healthy? (check these every time you deploy)

1. Open Admin -> Payments: the **Payment health** box says "All good".
2. `Webhook: Set` and "last event" is recent after you make a test payment.
3. Each job shows a recent time and no "(failed)".
4. Refunds waiting is 0 and "need attention" is 0.
5. From your computer, with the production `.env` values: `python manage.py check_payments_setup` shows no `[FAIL]`.

---------------------------------------------------------------------------------------------------------------

## PART F: When something looks wrong

| You see | It means |
|---|---|
| **Refunds waiting 0, but "Refunds issued" keeps going up** | Normal. "Refunds issued" counts every refund promised to customers; "waiting" only counts ones not yet accepted by Razorpay. Refunds are sent a moment after the cancel, so they are not waiting. Check **Recent refunds** to see each one and its status. |
| A refund says "Test mode: simulated" | Razorpay Test Mode refused or can't process it, so the app records a fake id. Nothing real moved. In Live mode a refused refund shows as **Needs attention** instead. |
| Seller's **Returns** page is empty | That page lists (a) customer return requests, which exist only after a customer returns a *delivered* item within the return window (default 7 days, Admin -> Settings), and (b) parcels coming back undelivered (top box, new). Parcels bounced by failed delivery used to appear only under Deliveries. |
| Webhook returns HTTP 400 "Invalid signature" | The secret in the Razorpay dashboard and `RAZORPAY_WEBHOOK_SECRET` differ (watch for spaces). |
| Webhook returns 503 | `RAZORPAY_WEBHOOK_SECRET` is not set on that server. |
| Payment health: "Background jobs have not run" | The scheduler is not running. Start `run_jobs --loop 60` locally, or fix the cron-job.org job (check the token header and POST method). |
| Unpaid orders are not cancelled | Same cause. Also remember the minimum wait: 5 minutes (QR orders 20). |
| A customer paid but the order says cancelled | They paid after the 5-minute window. The app refunds it automatically ("Payment will be refunded"); see Recent refunds. |
