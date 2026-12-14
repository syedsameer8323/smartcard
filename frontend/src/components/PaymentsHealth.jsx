import { useState } from "react";
import { useToast } from "./Toast.jsx";
import { adminApi, errorText } from "../services/admin.js";
import { useAsync } from "../utils/hooks.js";
import { money } from "../utils/format.js";

const ago = (iso) => {
  if (!iso) return "never";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};
const JOB = { expire_abandoned_orders: "Cancel unpaid orders", send_refunds: "Send refunds", courier_claims: "Courier confirmations", cleanup: "Cleanup" };

/** Is money flowing correctly? Shows what is misconfigured and the refunds a person has to look at. */
export default function PaymentsHealth({ isSuper }) {
  const res = useAsync(() => adminApi.paymentsHealth(), []);
  const toast = useToast();
  const [busy, setBusy] = useState(null);
  const d = res.data;
  if (res.error || !d) return null;
  const act = async (id, fn, ok) => {
    setBusy(id);
    try { await fn(); toast.success(ok); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(null); }
  };
  const done = (r) => {
    const reference = window.prompt(`Reference of the refund you made for ${r.order_code} (Razorpay refund id or bank UTR):`);
    if (reference) act(r.id, () => adminApi.markRefundDone(r.id, reference), "Refund recorded as done.");
  };
  return (
    <section className="panel pad" style={{ marginBottom: "1rem" }} aria-label="Payment health">
      <div style={{ display: "flex", justifyContent: "space-between", gap: ".5rem", flexWrap: "wrap", alignItems: "center" }}>
        <h3 style={{ margin: 0 }}>Payment health</h3>
        <span className={`status ${d.problems.length ? "status-cancelled" : "status-delivered"}`}>{d.problems.length ? `${d.problems.length} thing${d.problems.length > 1 ? "s" : ""} to fix` : "All good"}</span>
      </div>
      {d.problems.length > 0 && <ul style={{ margin: ".6rem 0 0", paddingLeft: "1.2rem", color: "var(--err)" }}>{d.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      <div className="stat-grid" style={{ marginTop: ".75rem" }}>
        <div className="stat"><div><small>Razorpay mode</small><b>{d.mode === "live" ? "Live" : d.mode === "test" ? "Test" : "Not set up"}</b></div></div>
        <div className="stat"><div><small>Webhook</small><b>{d.webhook_secret_set ? "Set" : "Missing"}</b><em>last event {ago(d.last_webhook_at)}</em></div></div>
        <div className="stat"><div><small>Unpaid online orders</small><b>{d.unpaid_online_orders}</b><em>cancelled automatically after 5 min</em></div></div>
        <div className="stat"><div><small>Refunds sent (30 days)</small><b>{d.refund_totals.sent_count}</b><em>{money(d.refund_totals.sent_amount)}{d.refund_totals.simulated_count ? ` · ${d.refund_totals.simulated_count} simulated (test mode)` : ""}</em></div></div>
        <div className="stat"><div><small>Refunds waiting</small><b>{d.refund_totals.waiting_count}</b><em>{money(d.refund_totals.waiting_amount)} · {d.refunds.needs_attention || 0} need attention</em></div></div>
      </div>
      <div style={{ marginTop: ".75rem", display: "flex", gap: ".5rem", flexWrap: "wrap" }}>
        {Object.entries(d.jobs).map(([name, j]) => <span key={name} className="mode-chip" title={j.summary}>{JOB[name] || name}: {j.last_run ? ago(j.last_run) : "never run"}{j.ok === false ? " (failed)" : ""}</span>)}
      </div>
      {d.recent_refunds?.length > 0 && (
        <div className="table-wrap" style={{ marginTop: ".75rem" }}>
          <h4 style={{ margin: ".25rem 0" }}>Recent refunds</h4>
          <table className="table">
            <thead><tr><th>Order</th><th>Amount</th><th>Status</th><th>When</th></tr></thead>
            <tbody>{d.recent_refunds.map((r) => (
              <tr key={r.id}>
                <td><b>{r.order_code}</b><small className="muted block">{r.kind.replace("_", " ")}{r.method === "manual" ? " · cash on delivery" : ""}</small>{r.items?.length > 0 && <small className="block">{r.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</small>}{r.approved_by && <small className="muted block">approved by {r.approved_by}</small>}</td>
                <td>{money(r.amount)}</td>
                <td>{{ processed: "Sent", queued: "Waiting to be sent", sending: "Sending", failed: "Failed, will retry", needs_attention: "Needs attention", to_pay: "Ready to pay", awaiting_details: "Waiting for customer's details", awaiting_admin: "Waiting for your approval" }[r.status] || r.status}
                  {r.simulated && <small className="block" style={{ color: "var(--amber)" }}>Test mode: simulated, nothing was really sent</small>}
                  {r.last_error && r.status !== "processed" && <small className="muted block">{r.last_error}</small>}</td>
                <td>{ago(r.created_at)}</td>
              </tr>
            ))}</tbody>
          </table>
          <small className="muted">The refund amount on the page above counts every refund promised to customers; this table shows what was actually sent.</small>
        </div>
      )}
      {d.online_to_approve?.length > 0 && (
        <div className="table-wrap" style={{ marginTop: ".75rem" }}>
          <h4 style={{ margin: ".25rem 0" }}>Online refunds waiting for your approval</h4>
          <table className="table">
            <thead><tr><th>Order</th><th>What it is for</th><th>Amount</th><th /></tr></thead>
            <tbody>{d.online_to_approve.map((r) => (
              <tr key={r.id}>
                <td><b>{r.order_code}</b><small className="muted block">{r.customer_name} · {r.payment_method.toUpperCase()}</small></td>
                <td className="wrap">{r.items.length ? r.items.map((i) => <small key={i.id} className="block"><b>{i.name}</b> ×{i.quantity}{i.variant ? ` (${i.variant})` : ""}</small>) : <small className="block">Whole order</small>}<small className="muted block">{r.reason}</small></td>
                <td><b>{money(r.amount)}</b></td>
                <td className="right nowrap">{isSuper && <>
                  <button className="btn btn-primary btn-sm" disabled={busy === r.id} onClick={() => act(r.id, () => adminApi.approveRefund(r.id), "Refund approved and sent to Razorpay.")}>Approve &amp; send</button>
                  <button className="btn btn-ghost btn-sm" disabled={busy === r.id} onClick={() => done(r)}>I refunded it myself</button>
                </>}</td>
              </tr>
            ))}</tbody>
          </table>
          <small className="muted">Online refunds do not go out by themselves. Approve to send the money back through Razorpay, or refund it yourself and record the reference. The customer is told either way.</small>
        </div>
      )}
      {d.cod_to_pay?.length > 0 && (
        <div className="table-wrap" style={{ marginTop: ".75rem" }}>
          <h4 style={{ margin: ".25rem 0" }}>Cash-on-delivery refunds to pay</h4>
          <table className="table">
            <thead><tr><th>Order</th><th>Amount</th><th>Send to</th><th /></tr></thead>
            <tbody>{d.cod_to_pay.map((r) => (
              <tr key={r.id}>
                <td><b>{r.order_code}</b></td>
                <td><b>{money(r.amount)}</b></td>
                <td className="wrap">{r.payout_method === "upi" ? "UPI" : "Bank"}: {r.payout}</td>
                <td className="right nowrap">{isSuper && <button className="btn btn-primary btn-sm" disabled={busy === r.id} onClick={() => done(r)}>Mark as paid</button>}</td>
              </tr>
            ))}</tbody>
          </table>
          <small className="muted">Pay the customer yourself (UPI or bank transfer), then mark it paid with the transfer reference. The customer is told.</small>
        </div>
      )}
      {d.attention.length > 0 && (
        <div className="table-wrap" style={{ marginTop: ".75rem" }}>
          <table className="table">
            <thead><tr><th>Order</th><th>Amount</th><th>Status</th><th>Problem</th><th /></tr></thead>
            <tbody>{d.attention.map((r) => (
              <tr key={r.id}>
                <td><b>{r.order_code}</b><small className="muted block">{r.kind.replace("_", " ")}</small></td>
                <td>{money(r.amount)}</td>
                <td>{r.status.replace("_", " ")}<small className="muted block">{r.attempts} attempt{r.attempts === 1 ? "" : "s"}</small></td>
                <td className="wrap">{r.last_error || "—"}</td>
                <td className="right nowrap">{isSuper && <>
                  <button className="btn btn-outline btn-sm" disabled={busy === r.id} onClick={() => act(r.id, () => adminApi.retryRefund(r.id), "Refund retried.")}>Retry</button>
                  <button className="btn btn-ghost btn-sm" disabled={busy === r.id} onClick={() => done(r)}>I refunded it myself</button>
                </>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
