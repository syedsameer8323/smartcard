import { useState } from "react";
import { Link } from "react-router-dom";
import ProductImage from "../../components/ProductImage.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { returnsApi } from "../../services/shop.js";
import { money, shortDate } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/phase3b.css";

const STEPS = ["requested", "approved", "received", "completed"];

/** Cash-on-delivery refunds: SmartCart holds the cash, so it needs to know where to send the money. */
function PayoutForm({ r, onSaved }) {
  const toast = useToast();
  const [f, setF] = useState({ method: "upi", upi_id: "", account_name: "", account_number: "", ifsc: "" });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    setBusy(true);
    try { await returnsApi.payout(r.id, f); toast.success("Thanks. We'll send your refund to this account."); onSaved(); }
    catch (e) { toast.error(parseApiError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="payout-form">
      <small><b>Where should we send your {money(r.refund_amount || 0)} refund?</b> You paid cash, so we'll pay you back by UPI or bank transfer.</small>
      <select className="ctl" aria-label="Refund method" value={f.method} onChange={set("method")}><option value="upi">UPI ID</option><option value="bank">Bank account</option></select>
      {f.method === "upi" ? (
        <input className="ctl" placeholder="yourname@okbank" aria-label="UPI ID" value={f.upi_id} onChange={set("upi_id")} />
      ) : (
        <>
          <input className="ctl" placeholder="Account holder name" aria-label="Account holder name" value={f.account_name} onChange={set("account_name")} />
          <input className="ctl" inputMode="numeric" placeholder="Account number" aria-label="Account number" value={f.account_number} onChange={set("account_number")} />
          <input className="ctl" placeholder="IFSC code" aria-label="IFSC code" value={f.ifsc} onChange={set("ifsc")} />
        </>
      )}
      <button className="btn btn-primary btn-sm" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save refund details"}</button>
    </div>
  );
}

/** Where the item is on its way back, and the code the rider needs when they collect it. */
function PickupInfo({ r }) {
  const p = r.pickup;
  if (!p || p.status === "cancelled") return null;
  const LINE = {
    awaiting_partner: "We're arranging a pickup. Keep the item packed.",
    assigned: p.rider ? `${p.rider} will collect it from you.` : "A rider will collect it from you.",
    in_transit: p.mode === "courier" ? `Collected by ${p.courier_name || "the courier"} and on its way to the seller.` : "Collected and on its way to the seller.",
    delivered: "The seller has the item and is checking it.",
    failed_attempt: `We couldn't collect it${p.failure ? ` (${p.failure.toLowerCase()})` : ""}. We'll try again or contact you.`,
  };
  return (
    <div className="payout-form">
      <small><b>Pickup:</b> {LINE[p.status] || p.status_label}</small>
      {p.mode === "courier" && p.tracking_number && <small className="muted block">Courier {p.courier_name} · tracking {p.tracking_number}{p.tracking_url ? <> · <a href={p.tracking_url} target="_blank" rel="noreferrer">track</a></> : null}</small>}
      {p.pickup_code && ["assigned", "failed_attempt"].includes(p.status) && p.mode === "local" && (
        <small className="block">Your pickup code: <b style={{ letterSpacing: ".2rem", fontSize: "1.1rem" }}>{p.pickup_code}</b> · tell it to the rider only when you hand over the item.</small>)}
      <small className="muted block">Pickup address: {p.address}</small>
    </div>
  );
}

export function ReturnProgress({ status }) {
  if (status === "rejected" || status === "cancelled") return <span className={`ret-chip ${status === "rejected" ? "bad" : "wait"}`}>{status === "rejected" ? "Declined" : "Cancelled"}</span>;
  const at = STEPS.indexOf(status);
  return (
    <ol className="ret-steps" aria-label={`Progress: ${status}`}>
      {STEPS.map((s, i) => <li key={s} className={i <= at ? "done" : ""}>{s === "received" ? "Item received" : s[0].toUpperCase() + s.slice(1)}</li>)}
    </ol>
  );
}

export default function Returns() {
  const toast = useToast();
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(null);
  const res = useAsync(() => returnsApi.list({ page }), [page]);
  const rows = res.data?.results || [];
  const cancel = async (id) => {
    setBusy(id);
    try { await returnsApi.cancel(id); toast.success("Request cancelled"); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(null); }
  };
  return (
    <>
      <PageHeader title="Returns & replacements" subtitle="Track requests for items you've received." />
      {res.error ? <EmptyState icon="alert" title="Couldn't load your requests" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        : res.loading && !res.data ? <Skeleton className="sk-hero" />
        : rows.length === 0 ? <EmptyState icon="box" title="No return requests" text="You can ask for a return or replacement from My orders within a few days of delivery." action={<Link className="btn btn-primary" to="/orders">Go to my orders</Link>} />
        : (
          <div className="ret-list">
            {rows.map((r) => (
              <article key={r.id} className="panel ret-card">
                <div className="mini-img"><ProductImage product={{ id: r.item.product || r.item.id, name: r.item.name, image_url: r.item.image_url }} /></div>
                <div className="grow">
                  <b>{r.item.name}</b>
                  <small className="muted block">{r.kind_label} · {r.reason_label} · {r.order_code} · {shortDate(r.created_at)}</small>
                  <ReturnProgress status={r.status} />
                  {r.note && <small className="muted block">You wrote: {r.note}</small>}
                  {r.seller_note && <small className="block">Seller: {r.seller_note}</small>}
                  {r.status === "completed" && r.kind === "refund" && (
                    <small className="good block">
                      {r.refund_reference === "queued" || (r.refund_reference && !r.refund_reference.startsWith("manual")) ? `Refund of ${money(r.refund_amount)} is being processed. SmartCart approves it and sends it to your original payment method.`
                        : r.refund_reference?.startsWith("manual:") ? `Refund of ${money(r.refund_amount)} sent to ${r.payout}. Reference ${r.refund_reference.slice(7)}.`
                        : r.payout ? `Refund of ${money(r.refund_amount)} will be sent to ${r.payout}, usually within 3 working days.`
                        : `Refund of ${money(r.refund_amount)} is waiting for your UPI or bank details.`}
                    </small>
                  )}
                  {r.status === "approved" && <PickupInfo r={r} />}
                  {r.needs_payout && <PayoutForm r={r} onSaved={res.reload} />}
                </div>
                {r.status === "requested" && <button className="btn btn-outline btn-sm" disabled={busy === r.id} onClick={() => cancel(r.id)}>Cancel request</button>}
              </article>
            ))}
          </div>
        )}
      {res.data && <Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} />}
    </>
  );
}
