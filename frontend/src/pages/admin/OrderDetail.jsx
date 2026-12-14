import { useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { money } from "../../utils/format.js";
import { PAY } from "./Orders.jsx";

const OVERRIDE = ["pending", "confirmed", "processing", "shipped", "out_for_delivery", "delivered"];
const fmt = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—");

export default function OrderDetail() {
  const { id } = useParams();
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const res = useAsync(() => adminApi.order(id), [id]);
  const [data, setData] = useState(null);
  const order = data || res.data;
  const [cancelling, setCancelling] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (fn, msg) => {
    setBusy(true);
    try { const { data: next } = await fn(); setData(next); toast.success(msg); setCancelling(false); setNote(""); }
    catch (e) { toast.error(errorText(e)); }
    finally { setBusy(false); }
  };

  if (res.error && !order) return <><PageHeader title="Order" /><EmptyState icon="alert" title="Couldn't load this order" text={res.error} action={<Link className="btn btn-primary" to="/admin/orders">Back to orders</Link>} /></>;
  if (!order) return <><PageHeader title="Order" /><Skeleton className="sk-hero" /></>;
  const canCancel = isSuper && order.items.some((i) => !["cancelled", "delivered"].includes(i.status));

  return (
    <>
      <PageHeader title={order.code} subtitle={`${order.customer_name} · ${fmt(order.created_at)}`} actions={<><Link className="btn btn-outline" to="/admin/orders">All orders</Link>{canCancel && <button className="btn btn-outline" onClick={() => setCancelling(true)}>Cancel order</button>}</>} />
      <div className="two-col">
        <section className="panel">
          <h3>Items</h3>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Item</th><th>Seller</th><th>Qty</th><th>Total</th><th>Status</th></tr></thead>
            <tbody>{order.items.map((i) => (
              <tr key={i.id}>
                <td><b>{i.name}</b>{i.cancel_note && <span className="adm-sub">{i.cancelled_by}: {i.cancel_note}</span>}{Number(i.refund_amount) > 0 && <span className="adm-sub">{i.refund_reference === "queued" ? `Refund ${money(i.refund_amount)} is waiting to be sent` : String(i.refund_reference || "").startsWith("test_refund_sim") ? `Refunded ${money(i.refund_amount)} (test mode, simulated)` : `Refunded ${money(i.refund_amount)}`}</span>}</td>
                <td>{i.seller_name || "—"}</td><td>{i.quantity}</td><td>{money(i.line_total)}</td>
                <td>{isSuper && i.status !== "cancelled"
                  ? <select className="ctl" value={i.status} disabled={busy} aria-label={`Status of ${i.name}`} onChange={(e) => run(() => adminApi.setItemStatus(order.id, i.id, { status: e.target.value }), "Status updated")}>{OVERRIDE.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</select>
                  : <StatusBadge status={i.status} />}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
        <section className="panel">
          <h3>Payment</h3>
          <div className="sum-row"><span>Subtotal</span><b>{money(order.subtotal)}</b></div>
          <div className="sum-row"><span>Discount{order.coupon_code ? ` (${order.coupon_code})` : ""}</span><b>−{money(order.discount_amount)}</b></div>
          <div className="sum-row"><span>Shipping</span><b>{Number(order.shipping_fee) > 0 ? money(order.shipping_fee) : "Free"}</b></div>
          <div className="sum-row total"><span>Total</span><b>{money(order.total)}</b></div>
          <p className="muted small">{order.payment_method.toUpperCase()} · {PAY[order.payment_status] || order.payment_status}{order.payment_reference ? ` · ${order.payment_reference}` : ""}</p>
          <h3 className="mt">Delivery address</h3>
          <p>{order.shipping.name}<br />{order.shipping.address}<br />{order.shipping.phone}{order.shipping.email ? ` · ${order.shipping.email}` : ""}</p>
          {order.shipping.instructions && <p className="muted small">Note: {order.shipping.instructions}</p>}
        </section>
      </div>

      {cancelling && <ConfirmModal title={`Cancel ${order.code}?`} message="Every item that has not been delivered is cancelled and stock is returned. If the customer paid online they are refunded automatically; if Razorpay is slow the refund is retried until it goes through." confirmLabel="Cancel order" dismissLabel="Keep order" busy={busy} confirmDisabled={!note.trim()} onClose={() => setCancelling(false)} onConfirm={() => run(() => adminApi.cancelOrder(order.id, { note }), "Order cancelled")}>
        <div className="adm-field"><label htmlFor="cancel-note">Reason (shared with the audit log)</label><textarea id="cancel-note" className="ctl" rows={3} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></div>
      </ConfirmModal>}
    </>
  );
}
