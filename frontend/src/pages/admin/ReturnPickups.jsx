import { useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { money, shortDate } from "../../utils/format.js";

const TABS = [["active", "Active"], ["failed_attempt", "Failed"], ["done", "Finished"], ["all", "All"]];
const CHIP = { awaiting_partner: "wait", assigned: "wait", in_transit: "wait", delivered: "good", failed_attempt: "bad", cancelled: "wait" };

function CourierForm({ onSubmit, busy }) {
  const [f, setF] = useState({ courier_name: "", tracking_number: "", courier_cost: "" });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="adm-filters" style={{ marginTop: ".5rem" }}>
      <input className="ctl" placeholder="Courier name" aria-label="Courier name" value={f.courier_name} onChange={set("courier_name")} />
      <input className="ctl" placeholder="Tracking number" aria-label="Tracking number" value={f.tracking_number} onChange={set("tracking_number")} />
      <input className="ctl" inputMode="decimal" placeholder="Charge ₹" aria-label="Courier charge" value={f.courier_cost} onChange={set("courier_cost")} style={{ maxWidth: 110 }} />
      <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => onSubmit(f)}>Book courier</button>
    </div>
  );
}

function Card({ p, isSuper, run, busy }) {
  const [rider, setRider] = useState("");
  const [courier, setCourier] = useState(false);
  const canMove = ["awaiting_partner", "assigned"].includes(p.status);
  const act = (action, body, ok) => run(p.id, action, body, ok);
  return (
    <article className="ret-card" style={{ alignItems: "flex-start" }}>
      <div className="grow">
        <b>{p.item.name}</b> <span className="muted">× {p.item.quantity}</span>
        <small className="muted block"><Link to={`/admin/orders/${p.order_id}`}>{p.order_code}</Link> · {p.code} · {p.return_kind === "replacement" ? "Replacement" : "Return"} ({p.reason}) · {shortDate(p.created_at)}</small>
        <small className="block">📍 Collect from <b>{p.customer.name}</b> · {p.customer.phone} · {p.customer.address}{p.customer.approximate ? " (location found from the address)" : ""}</small>
        <small className="block">🏬 Take to <b>{p.seller.name}</b> · {p.seller.address || "no pickup address set"}{p.distance_km != null ? ` · ${p.distance_km} km` : ""}</small>
        <small className="block"><span className={`ret-chip ${CHIP[p.status]}`}>{p.status_label}</span>
          {p.partner ? ` · rider ${p.partner.name}` : ""}{p.mode === "courier" ? " · courier (too far for a rider)" : ""}{p.attempts ? ` · ${p.attempts} failed attempt${p.attempts > 1 ? "s" : ""}` : ""}</small>
        {p.failure && p.status === "failed_attempt" && <small className="bad block">Last attempt: {p.failure.label}{p.failure.note ? ` (${p.failure.note})` : ""}</small>}
        {p.locations_missing?.length > 0 && <small className="bad block">Can't send a rider yet: {p.locations_missing.join(" and ")}.</small>}
        {p.courier && <small className="block">Courier {p.courier.name} · {p.courier.tracking_number} · {money(p.courier.cost)}{p.courier.paid_at ? " · paid" : " · not paid yet"}</small>}
        {p.status === "delivered" && <small className="good block">Reached the seller {shortDate(p.delivered_at)}{p.partner_fee ? ` · rider fee ${money(p.partner_fee)}` : ""}</small>}
        {p.cancel_note && <small className="muted block">Note: {p.cancel_note}</small>}

        {isSuper && canMove && p.mode === "local" && (
          <div className="adm-filters" style={{ marginTop: ".5rem" }}>
            <select className="ctl" value={rider} onChange={(e) => setRider(e.target.value)} aria-label="Choose a rider" style={{ maxWidth: 260 }}>
              <option value="">{p.eligible?.length ? "Choose a rider…" : "No rider in range"}</option>
              {(p.eligible || []).map((d) => <option key={d.id} value={d.id}>{d.name}{d.km != null ? ` · ${d.km} km` : ""} · {d.active} active</option>)}
            </select>
            <button className="btn btn-primary btn-sm" disabled={busy || !rider} onClick={() => act("assign", { partner_id: Number(rider) }, "Rider assigned.")}>{p.status === "assigned" ? "Reassign" : "Assign"}</button>
            <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => act("auto-assign", {}, "Nearest rider assigned.")}>Auto-assign</button>
          </div>
        )}
        {isSuper && canMove && <div style={{ marginTop: ".4rem" }}>
          <button className="btn btn-ghost btn-sm" onClick={() => setCourier(!courier)}>{courier ? "Hide courier form" : "Book a courier instead"}</button>
          {courier && <CourierForm busy={busy} onSubmit={(f) => act("courier", f, "Courier booked. The customer and seller were told.")} />}
        </div>}
        {isSuper && p.status === "in_transit" && p.mode === "courier" && <div style={{ marginTop: ".4rem" }}>
          <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => act("courier-delivered", {}, "Marked as reached the seller.")}>Courier delivered it to the seller</button>
        </div>}
        {isSuper && p.courier && !p.courier.paid_at && p.status !== "cancelled" && <div style={{ marginTop: ".4rem" }}>
          <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => { const reference = window.prompt("Payment reference for the courier (optional):", ""); if (reference !== null) act("courier-payment", { reference }, "Courier marked as paid."); }}>Mark courier as paid</button>
        </div>}
        {isSuper && p.status === "failed_attempt" && <div style={{ marginTop: ".5rem", display: "flex", gap: ".4rem", flexWrap: "wrap" }}>
          {p.attempts < 2 && <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => act("retry", {}, "Pickup retried with a new code.")}>Retry with the same rider</button>}
          <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => { const note = window.prompt("Why is it being closed? (the customer will see this)", "We could not reach you to collect the item."); if (note !== null) act("cancel", { close_return: true, note }, "Pickup closed and the return cancelled."); }}>Close pickup and cancel the return</button>
        </div>}
        {isSuper && ["assigned", "failed_attempt"].includes(p.status) && <small className="block" style={{ marginTop: ".4rem" }}>
          <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act("reset-code", {}, "New pickup code created.")}>Reset the pickup code</button></small>}
        {isSuper && ["awaiting_partner", "assigned", "in_transit"].includes(p.status) && <small className="block">
          <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => { const note = window.prompt("The customer returned it another way (for example dropped it at the shop). Note:", "Customer returned the item directly."); if (note !== null) act("cancel", { close_return: false, note }, "Pickup cancelled. The seller can confirm the item once they have it."); }}>No pickup needed (item returned another way)</button></small>}
      </div>
    </article>
  );
}

export default function ReturnPickups() {
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const [tab, setTab] = useState("active");
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.pickups({ status: tab, page }), [tab, page]);
  useEffect(() => { setPage(1); }, [tab]);
  const rows = res.data?.results || [];
  const counts = res.data?.counts || {};
  const run = async (id, action, body, ok) => {
    setBusy(true);
    try { await adminApi.pickupAction(id, action, body); toast.success(ok); res.reload(); }
    catch (e) { toast.error(errorText(e)); } finally { setBusy(false); }
  };
  return (
    <>
      <PageHeader title="Return pickups" subtitle="Collect approved returns from customers and bring them back to the seller." />
      <section className="panel flush">
        <div className="toolbar adm-filters">
          <div className="seg" role="tablist">{TABS.map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}{v === "failed_attempt" && counts.failed_attempt ? ` (${counts.failed_attempt})` : ""}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load pickups" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="truck" title="No pickups here" text="A pickup appears as soon as a return or replacement is approved." />
          : <div className="ret-list pad">{rows.map((p) => <Card key={p.id} p={p} isSuper={isSuper} run={run} busy={busy} />)}</div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>
    </>
  );
}
