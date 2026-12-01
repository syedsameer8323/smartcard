import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import MapView from "../../components/MapView.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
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

function ShipmentTracker({ shipment, now }) {
  const s = shipment;
  const live = s.last_ping_at && now - new Date(s.last_ping_at).getTime() < STALE_MS;
  const eta = s.status === "out_for_delivery" ? etaText(s.eta, now) : null;

  const markers = useMemo(() => {
    const list = [];
    if (s.destination) list.push({ key: "dest", ...s.destination, kind: "destination", label: "Your delivery location" });
    if (s.pickup) list.push({ key: "pickup", ...s.pickup, kind: "pickup", label: "Pickup" });
    if (s.location && s.status === "out_for_delivery") list.push({ key: "partner", ...s.location, kind: "partner", label: s.partner?.name || "Delivery partner" });
    return list;
  }, [s.destination, s.pickup, s.location, s.status, s.partner]);
  const trail = useMemo(() => (s.trail || []).map((p) => [p.lat, p.lng]), [s.trail]);

  return (
    <div className="track-grid">
      <div className="track-card">
        {markers.length ? (
          <MapView markers={markers} trail={trail} height={380} fitKey={`${s.id}-${s.status}`} />
        ) : (
          <div className="track-banner">
            We don't have a map pin for this address, so live location can't be drawn. The delivery partner will still reach you and you can follow the status below.
          </div>
        )}
        {s.status === "out_for_delivery" && (
          <span className={`track-live ${live ? "" : "stale"}`}>
            {live ? "Live location" : s.location ? "Waiting for the partner's signal…" : "Partner is starting out…"}
            {s.is_demo && <span className="demo-chip">Demo route</span>}
          </span>
        )}
      </div>

      <div className="track-card">
        <div className="dp-row">
          <h3>{s.items.map((i) => i.name).join(", ")}</h3>
          <StatusBadge status={s.status} />
        </div>

        {s.status === "awaiting_partner" && <p className="muted">Your parcel is packed. We're finding a delivery partner for it.</p>}
        {s.status === "assigned" && <p className="muted">{s.partner?.name || "A partner"} has been assigned and will set out soon. Live tracking starts when they do.</p>}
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
        data.shipments.map((s) => <ShipmentTracker key={s.id} shipment={s} now={now} />)
      )}
    </div>
  );
}
