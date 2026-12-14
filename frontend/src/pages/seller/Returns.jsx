import { useEffect, useState } from "react";
import ProductImage from "../../components/ProductImage.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { ReturnProgress } from "../customer/Returns.jsx";
import { parseApiError } from "../../services/api.js";
import { sellerApi } from "../../services/shop.js";
import { money, shortDate } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/phase3b.css";

const TABS = [["open", "Open"], ["completed", "Completed"], ["rejected", "Declined"], ["", "All"]];
const NEXT = { requested: [["approve", "Approve", "btn-primary"], ["reject", "Decline", "btn-outline"]], approved: [["received", "Mark item received", "btn-primary"]], received: [["complete", "Complete", "btn-primary"]] };
/** An approved return whose item is still on its way back: nobody can confirm receipt yet. */
const waitingForItem = (r) => r.status === "approved" && r.pickup && !["delivered", "cancelled"].includes(r.pickup.status);
const HELP = { complete: "For online payments the refund is sent to the customer's payment method. For cash orders SmartCart refunds the customer by UPI or bank transfer, so you don't have to." };

export function ReturnsTable({ api, actions = true }) {
  const toast = useToast();
  const [tab, setTab] = useState("open");
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [pending, setPending] = useState(null); // { r, action, label }
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => api.list({ status: tab || undefined, q: q.trim() || undefined, page }), [tab, page, q]);
  useEffect(() => { setPage(1); }, [tab, q]);
  const rows = res.data?.results || [];

  const run = async () => {
    setBusy(true);
    try { await api.act(pending.r.id, pending.action, note.trim()); toast.success("Updated"); setPending(null); setNote(""); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(false); }
  };
  return (
    <>
      <section className="panel flush">
        <div className="toolbar adm-filters">
          {api.searchable && <input className="ctl" type="search" placeholder="Search item, customer or seller…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search returns" style={{ maxWidth: 300 }} />}
          <div className="seg" role="tablist">{TABS.map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load returns" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="box" title="No return requests" text="Requests appear here when customers ask to return or replace delivered items." />
          : <div className="ret-list pad">{rows.map((r) => (
            <article key={r.id} className="ret-card">
              <div className="mini-img"><ProductImage product={{ id: r.item.product || r.item.id, name: r.item.name, image_url: r.item.image_url }} /></div>
              <div className="grow">
                <b>{r.item.name}</b> <span className="muted">× {r.item.quantity} · {money(r.item.price)}</span>
                <small className="muted block">{r.order_code} · {r.customer_name}{r.seller_name && api.searchable ? ` · seller ${r.seller_name}` : ""} · {shortDate(r.created_at)}</small>
                <small className="block"><b>{r.kind_label}</b>: {r.reason_label}</small>
                {r.note && <small className="block">"{r.note}"</small>}
                <ReturnProgress status={r.status} />
                {r.seller_note && <small className="muted block">Note: {r.seller_note}</small>}
                {r.status === "approved" && r.pickup && <small className="block">🚚 {r.pickup.status === "delivered" ? "The item reached the seller. Check it and mark it received." : waitingForItem(r) ? `Pickup: ${r.pickup.status_label}${r.pickup.rider ? ` (${r.pickup.rider})` : ""}${r.pickup.courier_name ? ` (${r.pickup.courier_name} ${r.pickup.tracking_number})` : ""}. You can confirm receipt once it arrives.` : "No pickup needed."}</small>}
                {r.status === "completed" && r.kind === "refund" && <small className="good block">Refund {money(r.refund_amount)} {String(r.refund_reference).startsWith("manual") ? "(SmartCart pays the customer)" : "(via payment gateway)"}</small>}
              </div>
              {actions && <div className="ret-actions">{(NEXT[r.status] || []).filter(([action]) => !(action === "received" && waitingForItem(r))).map(([action, label, cls]) => (
                <button key={action} className={`btn btn-sm ${cls}`} onClick={() => { setPending({ r, action, label }); setNote(""); }}>{label}</button>))}</div>}
            </article>))}</div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
      {pending && (
        <ConfirmModal title={`${pending.label}?`} message={HELP[pending.action] || "The customer will be notified."} confirmLabel={pending.label} busy={busy}
          confirmDisabled={pending.action === "reject" && !note.trim()} onClose={() => setPending(null)} onConfirm={run}>
          <div className="adm-field"><label htmlFor="rt-act-note">{pending.action === "reject" ? "Reason for the customer (required)" : "Note for the customer (optional)"}</label>
            <input id="rt-act-note" className="ctl" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></div>
        </ConfirmModal>
      )}
    </>
  );
}

/** Parcels SmartCart could not deliver and is bringing back. (Customer return requests are in the list below.) */
function ParcelsComingBack() {
  const toast = useToast();
  const res = useAsync(() => sellerApi.returningParcels(), []);
  const [busy, setBusy] = useState(null);
  const rows = res.data?.results || [];
  if (rows.length === 0) return null;
  const received = async (id) => {
    setBusy(id);
    try { await sellerApi.returnReceived(id); toast.success("Thanks. The stock has been put back."); res.reload(); }
    catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(null); }
  };
  const LABEL = { failed_attempt: "Delivery failed. SmartCart will retry or send it back.", returning: "On its way back to you", returned: "Back with you. Stock restored." };
  return (
    <section className="panel pad" style={{ marginBottom: "1rem" }}>
      <h3 style={{ marginTop: 0 }}>Parcels coming back to you</h3>
      <p className="muted small">These could not be delivered to the customer. Confirm each one when it arrives so the stock goes back on sale.</p>
      <div className="ret-list">{rows.map((s) => (
        <article key={s.id} className="ret-card">
          <div className="grow">
            <b>{s.order_code}</b> <span className="muted">· {s.customer_name}</span>
            <small className="block">{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</small>
            <small className="block">{LABEL[s.status]}{s.failure?.label ? ` (${s.failure.label.toLowerCase()})` : ""}</small>
          </div>
          {s.status === "returning" && <div className="ret-actions"><button className="btn btn-primary btn-sm" disabled={busy === s.id} onClick={() => received(s.id)}>I received this parcel back</button></div>}
        </article>))}</div>
    </section>
  );
}

export default function SellerReturns() {
  return (
    <>
      <PageHeader title="Returns & replacements" subtitle="Approve or decline customer requests, and confirm parcels that come back undelivered." />
      <ParcelsComingBack />
      <ReturnsTable api={{ list: sellerApi.returns, act: sellerApi.returnAction }} />
    </>
  );
}
