import { useEffect, useState } from "react";
import MapPicker from "../../components/MapPicker.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { sellerApi } from "../../services/shop.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/delivery.css";
import "../../styles/central-delivery.css";

function PickupCard() {
  const toast = useToast();
  const [pin, setPin] = useState(null);
  const [address, setAddress] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    sellerApi.pickup().then(({ data }) => {
      setAddress(data.pickup_address || "");
      if (data.pickup_lat != null) setPin({ lat: data.pickup_lat, lng: data.pickup_lng });
    }).finally(() => setLoaded(true));
  }, []);

  const save = async () => {
    if (!pin) return toast.error("Tap the map to drop a pin on your shop first.");
    setBusy(true);
    try {
      await sellerApi.savePickup({ pickup_lat: pin.lat, pickup_lng: pin.lng, pickup_address: address });
      toast.success("Pickup location saved.");
    } catch (e) {
      toast.error(parseApiError(e).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel pad">
      <h3>Pickup location</h3>
      <p className="muted small">Delivery partners collect your parcels here, and customers see it on the tracking map. Used for new shipments.</p>
      {loaded && <MapPicker value={pin} onChange={setPin} height={240} />}
      <div className="adm-field">
        <label htmlFor="pk-address">Pickup address</label>
        <input id="pk-address" className="ctl" maxLength={300} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Shop name, street, area" />
      </div>
      <button className="btn btn-primary" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save pickup location"}</button>
    </section>
  );
}

const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "");

/** Where a parcel is on its way from the seller's shelf to the customer's door. */
function steps(s) {
  if (["failed_attempt", "returning", "returned"].includes(s.status)) {
    return [["Delivery failed", true, false], ["Coming back to you", s.status !== "failed_attempt", s.status === "failed_attempt"], ["Back with you", s.status === "returned", s.status === "returning"]];
  }
  const left = ["out_for_delivery", "in_transit", "delivered"].includes(s.status);
  const assigned = left || s.status === "assigned";
  const courier = s.mode === "courier";
  return [
    ["Packed and ready", true, s.status === "awaiting_partner" && !courier],
    [courier ? "Courier booked" : "Rider assigned", assigned, s.status === "awaiting_partner" && courier],
    ["Picked up", left, s.status === "assigned"],
    ["Delivered", s.status === "delivered", s.status === "out_for_delivery" || s.status === "in_transit"],
  ];
}

function whoCollects(s) {
  if (s.status === "failed_attempt") return `The delivery failed (${s.failure?.label?.toLowerCase() || "see SmartCart"}). SmartCart will try again or send the parcel back to you.`;
  if (s.status === "returning") return "The parcel is on its way back to you. Please confirm when you receive it so the stock goes back on sale.";
  if (s.status === "returned") return "Back with you. The order was cancelled and the stock was restored.";
  if (s.status === "awaiting_partner") return "SmartCart is arranging a rider or courier. You'll be told when someone is on the way.";
  if (s.status === "assigned") return `${s.partner?.name || "A SmartCart rider"} is coming to collect this parcel. Keep it packed and ready.`;
  if (s.status === "out_for_delivery") return `${s.partner?.name || "The rider"} collected it and is delivering it now.`;
  if (s.status === "in_transit") return "Collected by a courier arranged by SmartCart.";
  if (s.status === "delivered") return "Delivered to the customer.";
  return "";
}

export default function Deliveries() {
  const res = useAsync(() => sellerApi.shipments(), []);
  const toast = useToast();
  const [busy, setBusy] = useState(null);
  const received = async (id) => {
    setBusy(id);
    try { await sellerApi.returnReceived(id); toast.success("Thanks. The stock has been put back."); res.reload(); }
    catch (e) { toast.error(parseApiError(e)); } finally { setBusy(null); }
  };
  const rows = res.data?.results || [];

  // Keep statuses fresh while the page is open.
  useEffect(() => {
    const t = window.setInterval(() => !document.hidden && res.reload(), 20000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      <PageHeader title="Pickups & delivery" subtitle="You pack and hand over. SmartCart picks up and delivers, and pays for the delivery." />
      <section className="panel pad" style={{ marginBottom: "1rem" }}>
        <b>How it works</b>
        <ol className="muted small" style={{ margin: ".4rem 0 0", paddingLeft: "1.2rem" }}>
          <li>Confirm the order, pack it, then mark it <b>Packed · ready for pickup</b> in Orders.</li>
          <li>SmartCart is told straight away and sends a delivery partner (or books a courier for far-away parcels).</li>
          <li>Hand the parcel over to whoever arrives. Delivery and shipping are free for you and your customer's order.</li>
        </ol>
      </section>
      <section className="panel flush">
        {res.error ? (
          <EmptyState icon="alert" title="Couldn't load pickups" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
        ) : res.loading && !res.data ? (
          <div className="pad"><Skeleton className="sk-hero" /></div>
        ) : rows.length === 0 ? (
          <EmptyState icon="truck" title="No parcels yet" text="When you mark an order item as packed and ready, it appears here and SmartCart arranges the pickup." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Order</th><th>Items</th><th>Progress</th></tr></thead>
              <tbody>
                {rows.map((s) => (
                  <tr key={s.id}>
                    <td><b>{s.order_code}</b><small className="muted block">{s.customer_name}</small>
                      {s.ready_for_pickup_at && <small className="muted block">Ready {when(s.ready_for_pickup_at)}</small>}</td>
                    <td className="wrap">{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</td>
                    <td>
                      <StatusBadge status={s.status} />
                      <ul className="dq-steps" style={{ marginTop: ".4rem" }}>
                        {steps(s).map(([label, done, now]) => <li key={label} className={done ? "done" : now ? "now" : ""}>{done ? "✓ " : ""}{label}</li>)}
                      </ul>
                      <small className="block" style={{ marginTop: ".35rem" }}>{whoCollects(s)}</small>
                      {s.status === "returning" && <button className="btn btn-primary btn-sm" style={{ marginTop: ".4rem" }} disabled={busy === s.id} onClick={() => received(s.id)}>I received this parcel back</button>}
                      {s.courier && <small className="muted block">{s.courier.name} · {s.courier.tracking_number}{s.courier.tracking_url && <> · <a href={s.courier.tracking_url} target="_blank" rel="noreferrer">track</a></>}</small>}
                      {s.status === "in_transit" && s.claim && !s.claim.disputed_at && <small className="muted block">The courier shows it delivered. Waiting for the customer to confirm.</small>}
                      {s.status === "in_transit" && s.claim?.disputed_at && <small className="block" style={{ color: "var(--err)" }}>The customer says it hasn't arrived. SmartCart is looking into it.</small>}
                      {s.status === "awaiting_partner" && !s.pickup_details?.point && !s.pickup_details?.address && <small className="block" style={{ color: "var(--err)" }}>Set your pickup location below so the rider can find you.</small>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <div style={{ marginTop: "1rem" }}><PickupCard /></div>
    </>
  );
}
