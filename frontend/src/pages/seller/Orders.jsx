import { Link } from "react-router-dom";
import { useState } from "react";
import ProductImage from "../../components/ProductImage.jsx";
import {
  ConfirmModal,
  EmptyState,
  PageHeader,
  Skeleton,
  StatusBadge,
} from "../../components/ui.jsx";
import { useToast } from "../../components/Toast.jsx";
import { parseApiError } from "../../services/api.js";
import { openSellerDocument, sellerApi } from "../../services/shop.js";
import "../../styles/phase4.css";
import { useAsync } from "../../utils/hooks.js";
import { money, shortDate, STATUS } from "../../utils/format.js";

const TABS = [
  "",
  "pending",
  "confirmed",
  "processing",
  "shipped",
  "out_for_delivery",
  "delivered",
  "cancelled",
];

const NEXT = {
  pending: ["confirmed", "Confirm order"],
  confirmed: ["processing", "Start processing"],
  processing: ["shipped", "Packed · ready for pickup"],
  shipped: ["out_for_delivery", "Mark out for delivery"],
  out_for_delivery: ["delivered", "Mark delivered"],
};

const CANCELLABLE_STATUSES = [
  "pending",
  "confirmed",
  "processing",
];

export default function Orders() {
  const toast = useToast();
  const [tab, setTab] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [cancel, setCancel] = useState(null);
  const [picked, setPicked] = useState(() => new Set()); // order ids ticked for printing
  const [printing, setPrinting] = useState("");

  const {
    data,
    loading,
    error,
    reload,
  } = useAsync(
    () => sellerApi.orders({ status: tab || undefined }),
    [tab],
  );

  const change = async (item, status) => {
    setBusyId(item.id);

    try {
      const { data: d } = await sellerApi.updateOrder(
        item.id,
        status,
      );

      toast.success(d.message);
      setCancel(null);
      reload();
    } catch (e) {
      toast.error(parseApiError(e).message);
    } finally {
      setBusyId(null);
    }
  };

  const printable = (data || []).filter((o) => !["cancelled", "delivered"].includes(o.status));
  const toggle = (id) => setPicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const print = async (kind) => {
    const ids = picked.size ? [...picked] : [...new Set(printable.map((o) => o.order_id))];
    if (!ids.length) { toast.error("There are no open orders to print."); return; }
    setPrinting(kind);
    try { await openSellerDocument(kind, ids.slice(0, 50)); }
    catch (e) { toast.error(parseApiError(e).message || "Couldn't open the document."); } finally { setPrinting(""); }
  };

  return (
    <>
      <PageHeader
        title="Orders"
        subtitle="Fulfil customer orders for your products"
        actions={(
          <div className="print-actions">
            <button className="btn btn-outline" disabled={!!printing} onClick={() => print("packing-slips")}>{printing === "packing-slips" ? "Opening…" : `Packing slips${picked.size ? ` (${picked.size})` : ""}`}</button>
            <button className="btn btn-outline" disabled={!!printing} onClick={() => print("labels")}>{printing === "labels" ? "Opening…" : `Shipping labels${picked.size ? ` (${picked.size})` : ""}`}</button>
          </div>
        )}
      />

      <section className="panel flush">
        <div className="toolbar">
          <div className="seg" role="tablist">
            {TABS.map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                className={tab === t ? "on" : ""}
                onClick={() => setTab(t)}
              >
                {t ? STATUS[t] || t : "All"}
              </button>
            ))}
          </div>
        </div>

        {error ? (
          <EmptyState
            icon="alert"
            title="Couldn't load orders"
            text={error}
            action={
              <button
                className="btn btn-primary"
                onClick={reload}
              >
                Try again
              </button>
            }
          />
        ) : loading && !data ? (
          <div className="pad">
            <Skeleton className="sk-hero" />
          </div>
        ) : (data || []).length === 0 ? (
          <EmptyState
            icon="truck"
            title="No orders here"
            text={
              tab
                ? `You have no ${(STATUS[tab] || tab).toLowerCase()} orders.`
                : "New orders will appear as customers check out."
            }
          />
        ) : (
          <div className="table-wrap">
            <table className={`table ${loading ? "dim" : ""}`}>
              <thead>
                <tr>
                  <th className="pick-col"><input type="checkbox" aria-label="Select all open orders" checked={printable.length > 0 && printable.every((o) => picked.has(o.order_id))}
                    onChange={(e) => setPicked(e.target.checked ? new Set(printable.map((o) => o.order_id)) : new Set())} /></th>
                  <th>Order</th>
                  <th>Item</th>
                  <th>Customer &amp; delivery</th>
                  <th>Total</th>
                  <th>Status</th>
                  <th className="right">Action</th>
                </tr>
              </thead>

              <tbody>
                {data.map((o) => (
                  <tr key={o.id}>
                    <td className="pick-col">{!["cancelled", "delivered"].includes(o.status) && <input type="checkbox" aria-label={`Select ${o.order_code} for printing`} checked={picked.has(o.order_id)} onChange={() => toggle(o.order_id)} />}</td>
                    <td>
                      <b>{o.order_code}</b>
                      <small className="muted block">
                        {shortDate(o.created_at)}
                      </small>
                      <small className="muted block">
                        {o.payment_method === "razorpay"
                          ? "Online (Razorpay)"
                          : o.payment_method === "upi_qr"
                            ? "Scan & Pay"
                            : "Cash on Delivery"}
                        {" · "}
                        {o.payment_status === "paid"
                          ? "Paid"
                          : o.payment_status === "failed"
                            ? "Failed"
                            : o.payment_status === "cod_pending"
                              ? "COD Pending"
                              : o.payment_status === "cod_collected"
                                ? "COD Collected"
                                : "Payment Pending"}
                      </small>
                    </td>

                    <td>
                      <div className="cell-product">
                        <div className="thumb-sm">
                          <ProductImage
                            product={{
                              id: o.product,
                              name: o.name,
                              image_url: o.image_url,
                            }}
                          />
                        </div>

                        <div>
                          <b>{o.name}</b>
                          <small className="muted">
                            Qty {o.quantity} · {money(o.price)}
                          </small>
                        </div>
                      </div>
                    </td>

                    <td className="wrap">
                      <b>{o.customer}</b>
                      <small className="muted block">
                        {o.ship_to}
                      </small>
                    </td>

                    <td>{money(o.line_total)}</td>

                    <td>
                      <StatusBadge status={o.status} />
                    </td>

                    <td className="right nowrap">
                      {o.has_shipment && ["shipped", "out_for_delivery"].includes(o.status) && (
                        <Link to="/seller/deliveries" className="btn btn-outline btn-sm">
                          Pickup status
                        </Link>
                      )}

                      {NEXT[o.status] && !(o.has_shipment && ["shipped", "out_for_delivery"].includes(o.status)) && (
                        <button
                          className="btn btn-primary btn-sm"
                          disabled={busyId === o.id}
                          onClick={() =>
                            change(o, NEXT[o.status][0])
                          }
                        >
                          {busyId === o.id
                            ? "Updating..."
                            : NEXT[o.status][1]}
                        </button>
                      )}

                      {CANCELLABLE_STATUSES.includes(o.status) && (
                        <button
                          className="btn btn-ghost btn-sm danger-text"
                          disabled={busyId === o.id}
                          onClick={() => setCancel(o)}
                        >
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {cancel && (
        <ConfirmModal
          title="Cancel this order item?"
          message={`${cancel.name} × ${cancel.quantity} for ${cancel.customer} will be cancelled and the stock returned.`}
          confirmLabel="Cancel order"
          busy={busyId === cancel.id}
          onConfirm={() => change(cancel, "cancelled")}
          onClose={() => setCancel(null)}
        />
      )}
    </>
  );
}