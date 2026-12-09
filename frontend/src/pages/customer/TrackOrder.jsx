import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import MapView from "../../components/MapView.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ordersApi } from "../../services/shop.js";
import { parseApiError } from "../../services/api.js";
import "../../styles/delivery.css";

const POLL_MS = 10000;
// A partner pings every 10-15s; three missed beats means the signal is probably gone.
const STALE_MS = 45000;

function etaText(iso, now) {
  if (!iso) return null;
  const mins = Math.round((new Date(iso).getTime() - now) / 60000);
  if (mins <= 1) return { big: "Arriving", small: "any moment now" };
  if (mins < 60) return { big: `${mins} min`, small: `around ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` };
  return { big: `${Math.floor(mins / 60)}h ${mins % 60}m`, small: `around ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` };
}

const ago = (iso, now) => {
  const sec = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  return sec < 60 ? `${sec} s ago` : sec < 3600 ? `${Math.round(sec / 60)} min ago` : `${Math.round(sec / 3600)} h ago`;
};

/** Courier parcels: the seller says it was delivered (with proof); the customer confirms or says it didn't arrive. */
function CourierConfirm({ s, onChanged }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [asking, setAsking] = useState(false);
  const c = s.claim;
  if (!c || s.status !== "in_transit") return null;
  const act = async (fn, ok) => { setBusy(true); try { await fn(); toast.success(ok); onChanged(); } catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(false); } };
  if (c.disputed_at) return <div className="courier-card"><b>We're looking into it</b><span className="muted">You told us this parcel hasn't arrived. SmartCart is checking with the seller and the courier.</span></div>;
  return (
    <div className="courier-card">
      <h3>📦 Did you receive this order?</h3>
      <span>The seller says {s.courier?.name || "the courier"} delivered it{c.note ? ` (${c.note})` : ""}.</span>
      {c.proof_url && <a href={c.proof_url} target="_blank" rel="noreferrer">View the seller's proof of delivery</a>}
      <span className="muted">If you don't reply, it will be marked delivered on {new Date(c.auto_confirm_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}.</span>
      {asking ? (
        <>
          <textarea className="ctl" rows={2} maxLength={300} placeholder="What happened? (for example: nothing has arrived)" value={reason} onChange={(e) => setReason(e.target.value)} aria-label="What happened" />
          <div style={{ display: "flex", gap: ".5rem" }}>
            <button className="btn btn-primary btn-sm" disabled={busy || reason.trim().length < 5} onClick={() => act(() => ordersApi.disputeCourier(s.id, reason.trim()), "Thanks. We'll look into it.")}>Send</button>
            <button className="btn btn-ghost btn-sm" onClick={() => setAsking(false)}>Cancel</button>
          </div>
        </>
      ) : (
        <div style={{ display: "flex", gap: ".5rem", flexWrap: "wrap" }}>
          <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => act(() => ordersApi.confirmCourier(s.id), "Thanks for confirming!")}>Yes, I received it</button>
          <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => setAsking(true)}>No, it hasn't arrived</button>
        </div>
      )}
    </div>
  );
}

function ShipmentTracker({ shipment, now, onChanged }) {
  const s = shipment;
  const live = s.last_ping_at && now - new Date(s.last_ping_at).getTime() < STALE_MS;
  const eta = s.status === "out_for_delivery" ? etaText(s.eta, now) : null;

  const markers = useMemo(() => {
    const list = [];
    if (s.destination) list.push({ key: "dest", ...s.destination, kind: "destination", label: "Your delivery location" });
    if (s.pickup) list.push({ key: "pickup", ...s.pickup, kind: "pickup", label: "Pickup" });
    if (s.location && s.status === "out_for_delivery") list.push({ key: "partner", ...s.location, kind: "partner", label: s.partner?.name || "Delivery partner", accuracy: s.accuracy_m });
    return list;
  }, [s.destination, s.pickup, s.location, s.status, s.partner]);
  const trail = useMemo(() => (s.trail || []).map((p) => [p.lat, p.lng]), [s.trail]);
  // Straight dashed line pickup to your door, so you can picture the trip before the partner sets out.
  const preview = useMemo(() => (s.pickup && s.destination ? [[s.pickup.lat, s.pickup.lng], [s.destination.lat, s.destination.lng]] : []), [s.pickup, s.destination]);

  return (
    <div className="track-grid">
      <div className="track-card">
        <CourierConfirm s={s} onChanged={onChanged} />
        {s.mode === "courier" ? (
          <div className="courier-card">
            <h3>🚚 Shipped by courier</h3>
            {s.courier ? (
              <>
                <span><b>{s.courier.name}</b> · Tracking number <b>{s.courier.tracking_number}</b></span>
                {s.courier.expected_delivery && <span className="muted">Expected by {new Date(`${s.courier.expected_delivery}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</span>}
                {s.courier.tracking_url && <a className="btn btn-outline btn-sm" href={s.courier.tracking_url} target="_blank" rel="noreferrer">Track with {s.courier.name}</a>}
              </>
            ) : <span className="muted">The seller is arranging a courier because the delivery address is far from the shop. You'll see the tracking number here once it's handed over.</span>}
          </div>
        ) : markers.length ? (
          <>
            <MapView markers={markers} trail={trail} preview={s.status === "delivered" ? [] : preview} height={380} fitKey={`${s.id}-${s.status}`} />
            <div className="map-legend" aria-hidden="true"><span>🏬 Pickup</span><span>🛵 Delivery partner</span><span>🏠 Your address</span>{trail.length > 1 && <span><i className="lg-line" /> Path taken</span>}</div>
          </>
        ) : (
          <div className="track-banner">
            We don't have a map pin for this address, so live location can't be drawn. The delivery partner will still reach you and you can follow the status below.
          </div>
        )}
        {s.status === "out_for_delivery" && (
          <span className={`track-live ${live ? "" : "stale"}`}>
            {live ? `Live location · updated ${ago(s.last_ping_at, now)}` : s.location ? `Last seen ${ago(s.last_ping_at, now)}. The partner's phone may be offline or in the background.` : "Partner is starting out…"}
            {s.is_demo && <span className="demo-chip">Demo route</span>}
          </span>
        )}
      </div>

      <div className="track-card">
        <div className="dp-row">
          <h3>{s.items.map((i) => i.name).join(", ")}</h3>
          <StatusBadge status={s.status} />
        </div>

        {s.status === "awaiting_partner" && s.mode !== "courier" && <p className="muted">Your parcel is packed. We're finding a delivery partner for it.</p>}
        {s.status === "in_transit" && <p className="muted">Your parcel is with the courier. Use the tracking number above to follow it.</p>}
        {s.status === "assigned" && <p className="muted">{s.partner?.name || "A partner"} has been assigned and will set out soon. Live tracking starts when they do.</p>}
        {s.status === "failed_attempt" && <p className="muted">We couldn't deliver this parcel{s.failure?.label ? `: ${s.failure.label.toLowerCase()}` : ""}. {s.delivery_attempts >= 2 ? "It will be returned to the seller and any payment refunded." : "We'll try again soon. Please make sure someone can receive it and your phone is on."}</p>}
        {s.status === "returning" && <p className="muted">This parcel is going back to the seller. Any payment will be refunded once it arrives there.</p>}
        {s.status === "returned" && <p className="muted">This parcel was returned to the seller and the order was cancelled. Any payment has been refunded.</p>}
        {s.status === "delivered" && <p className="good">Delivered{s.delivered_at ? ` on ${new Date(s.delivered_at).toLocaleString("en-IN")}` : ""}. Enjoy!</p>}

        {eta && (
          <div className="track-eta" aria-live="polite">
            <b>{eta.big}</b>
            <span className="muted">{eta.small}</span>
          </div>
        )}

        {s.partner && s.status !== "delivered" && (
          <div className="track-partner">
            <div className="avatar sm" aria-hidden="true">{s.partner.name[0].toUpperCase()}</div>
            <div className="grow">
              <b>{s.partner.name}</b>
              <small className="muted block">{[s.partner.vehicle, s.partner.vehicle_number].filter(Boolean).join(" · ")}</small>
            </div>
            <a className="btn btn-primary btn-sm" href={`tel:${s.partner.phone}`} aria-label={`Call ${s.partner.name}`}>📞 Call</a>
          </div>
        )}

        {s.delivery_otp && (
          <div>
            <b>Your delivery code</b>
            <small className="muted block">Tell this to the delivery partner at your door, and only then. It confirms you received the parcel.</small>
            <div className="track-otp" aria-label={`Delivery code ${s.delivery_otp.split("").join(" ")}`}>
              {s.delivery_otp.split("").map((d, i) => <span key={i}>{d}</span>)}
            </div>
          </div>
        )}

        <small className="muted">Delivering to: {s.destination_address}</small>
      </div>
    </div>
  );
}

export default function TrackOrder() {
  const { id } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const timer = useRef(null);

  const load = useCallback(async () => {
    try {
      const { data: d } = await ordersApi.tracking(id);
      setData(d);
      setError("");
    } catch (e) {
      setError(parseApiError(e).message);
    }
  }, [id]);

  useEffect(() => {
    load();
    // Polling, not WebSockets: simple on gunicorn/Render, and 10s is plenty for a delivery map.
    const start = () => { timer.current = window.setInterval(() => { load(); setNow(Date.now()); }, POLL_MS); };
    const stop = () => window.clearInterval(timer.current);
    const onVisibility = () => { stop(); if (!document.hidden) { load(); start(); } };
    start();
    document.addEventListener("visibilitychange", onVisibility);
    const clock = window.setInterval(() => setNow(Date.now()), 15000);
    return () => { stop(); window.clearInterval(clock); document.removeEventListener("visibilitychange", onVisibility); };
  }, [load]);

  return (
    <div className="track-page">
      <PageHeader
        title={data ? `Track order ${data.order_code}` : "Track order"}
        subtitle="Live delivery status"
        actions={<Link to="/orders" className="btn btn-outline btn-sm">← My orders</Link>}
      />
      {error && !data ? (
        <EmptyState icon="alert" title="Couldn't load tracking" text={error} action={<button className="btn btn-primary" onClick={load}>Try again</button>} />
      ) : !data ? (
        <Skeleton className="sk-hero" />
      ) : data.shipments.length === 0 ? (
        <EmptyState icon="truck" title="Not shipped yet" text="Live tracking appears here once the seller ships your order." />
      ) : (
        data.shipments.map((s) => <ShipmentTracker key={s.id} shipment={s} now={now} onChanged={load} />)
      )}
    </div>
  );
}
