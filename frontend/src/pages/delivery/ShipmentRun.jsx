import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import MapView from "../../components/MapView.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import { buildRoute, offsetPoint } from "../../utils/route.js";

const SEND_EVERY_MS = 12000; // real GPS: one ping every ~12s (spec: 10-15s)
const SIM_EVERY_MS = 3000; // demo route: faster so a demo is watchable

export default function ShipmentRun() {
  const { id } = useParams();
  const toast = useToast();
  const [s, setS] = useState(null);
  const [error, setError] = useState("");
  const [simAllowed, setSimAllowed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [otp, setOtp] = useState("");
  const [here, setHere] = useState(null);
  const [gps, setGps] = useState({ state: "idle", msg: "", lastSent: null });
  const [sim, setSim] = useState({ on: false, progress: 0 });

  const watchId = useRef(null);
  const lastSent = useRef(0);
  const simTimer = useRef(null);
  const wakeLock = useRef(null);

  const load = useCallback(async () => {
    try {
      const { data } = await deliveryApi.shipment(id);
      setS(data);
      setError("");
    } catch (e) {
      setError(parseApiError(e).message);
    }
  }, [id]);

  useEffect(() => { load(); deliveryApi.me().then(({ data }) => setSimAllowed(!!data.simulation_allowed)).catch(() => {}); }, [load]);

  const send = useCallback(async (lat, lng, extra = {}) => {
    try {
      await deliveryApi.ping(id, { lat, lng, ...extra });
      setGps((g) => ({ ...g, state: "sharing", msg: "", lastSent: Date.now() }));
    } catch (e) {
      // A failed ping is not fatal: the next one will go through. Surface it quietly.
      setGps((g) => ({ ...g, state: "warn", msg: parseApiError(e).message }));
    }
  }, [id]);

  const stopGps = useCallback(() => {
    if (watchId.current != null) navigator.geolocation.clearWatch(watchId.current);
    watchId.current = null;
    wakeLock.current?.release?.().catch(() => {});
    wakeLock.current = null;
  }, []);

  const stopSim = useCallback(() => {
    window.clearInterval(simTimer.current);
    simTimer.current = null;
    setSim((x) => ({ ...x, on: false }));
  }, []);

  const startGps = useCallback(async () => {
    if (!navigator.geolocation) return setGps({ state: "error", msg: "This device can't share its location.", lastSent: null });
    if (watchId.current != null) return;
    try { wakeLock.current = await navigator.wakeLock?.request("screen"); } catch { /* optional nicety */ }
    setGps((g) => ({ ...g, state: "starting", msg: "" }));
    watchId.current = navigator.geolocation.watchPosition(
      (pos) => {
        const { latitude: lat, longitude: lng, accuracy } = pos.coords;
        setHere({ lat, lng });
        const now = Date.now();
        if (now - lastSent.current >= SEND_EVERY_MS) {
          lastSent.current = now;
          send(lat, lng, { accuracy });
        }
      },
      (err) => setGps({ state: "error", lastSent: null, msg: err.code === 1 ? "Location is blocked. Allow location access for this site in your browser settings, then reload." : "Can't find your location. Move to an open area." }),
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 },
    );
  }, [send]);

  // Real GPS runs whenever the parcel is out for delivery (also after a page reload), unless demoing.
  const outForDelivery = s?.status === "out_for_delivery";
  useEffect(() => {
    if (outForDelivery && !sim.on) startGps();
    if (!outForDelivery || sim.on) stopGps();
    return undefined;
  }, [outForDelivery, sim.on, startGps, stopGps]);
  useEffect(() => () => { stopGps(); window.clearInterval(simTimer.current); }, [stopGps]);

  const startSim = async () => {
    if (!s?.destination) return toast.error("This order has no destination pin to drive to.");
    stopGps();
    const to = [s.destination.lat, s.destination.lng];
    const from = here ? [here.lat, here.lng] : s.pickup ? [s.pickup.lat, s.pickup.lng] : offsetPoint(to);
    const path = await buildRoute(from, to);
    let i = 0;
    setSim({ on: true, progress: 0 });
    simTimer.current = window.setInterval(() => {
      const [lat, lng] = path[Math.min(i, path.length - 1)];
      setHere({ lat, lng });
      send(lat, lng, { simulated: true });
      setSim({ on: true, progress: Math.round((i / (path.length - 1)) * 100) });
      if (i >= path.length - 1) {
        window.clearInterval(simTimer.current);
        simTimer.current = null;
        setSim({ on: false, progress: 100 });
        toast.success("Demo route finished. Enter the customer's code to complete.");
      }
      i += 1;
    }, SIM_EVERY_MS);
  };

  const act = async (fn, okMsg) => {
    setBusy(true);
    try {
      const { data } = await fn();
      if (okMsg) toast.success(data?.message || okMsg);
      await load();
      return true;
    } catch (e) {
      toast.error(parseApiError(e).message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const deliver = async () => {
    if (await act(() => deliveryApi.deliver(id, otp), "Delivered")) {
      stopSim();
      stopGps();
      setOtp("");
    }
  };

  const markers = useMemo(() => {
    if (!s) return [];
    const list = [];
    if (s.destination) list.push({ key: "d", ...s.destination, kind: "destination", label: "Customer" });
    if (s.pickup && s.status === "assigned") list.push({ key: "p", ...s.pickup, kind: "pickup", label: "Pickup" });
    if (here && s.status === "out_for_delivery") list.push({ key: "me", ...here, kind: "partner", label: "You" });
    return list;
  }, [s, here]);

  if (error && !s) return <EmptyState icon="alert" title="Couldn't open this delivery" text={error} action={<Link className="btn btn-primary" to="/delivery">Back</Link>} />;
  if (!s) return <Skeleton className="sk-hero" />;

  const nav = s.destination ? `https://www.google.com/maps/dir/?api=1&destination=${s.destination.lat},${s.destination.lng}&travelmode=driving` : null;
  const locked = s.otp_attempts >= 5;

  return (
    <>
      <Link to="/delivery" className="btn btn-ghost btn-sm" style={{ justifySelf: "start" }}>← All deliveries</Link>

      <div className="dp-card">
        <div className="dp-row"><h3>{s.order_code}</h3><StatusBadge status={s.status} /></div>
        <span>{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</span>
        {s.payment.collect_cash && <div className="dp-cash">Collect ₹{s.payment.collect_cash} in cash at the door</div>}
      </div>

      {markers.length > 0 && <MapView markers={markers} height={280} fitKey={`${s.id}-${s.status}`} />}

      <div className="dp-card">
        <b>Deliver to</b>
        <span>{s.customer.name}</span>
        <small className="muted">{s.destination_address}</small>
        {s.customer.instructions && <small>📝 {s.customer.instructions}</small>}
        <div className="dp-row">
          <a className="btn btn-outline btn-sm" href={`tel:${s.customer.phone}`}>📞 Call customer</a>
          {nav && <a className="btn btn-outline btn-sm" href={nav} target="_blank" rel="noreferrer">🧭 Navigate</a>}
        </div>
        {s.status === "assigned" && s.pickup_address && <small className="muted">Pickup: {s.pickup_address}</small>}
      </div>

      {s.status === "assigned" && (
        <button className="btn btn-primary dp-big" disabled={busy} onClick={() => act(() => deliveryApi.start(id), "Delivery started. Sharing your live location.")}>
          {busy ? "Starting…" : "Start delivery"}
        </button>
      )}

      {s.status === "out_for_delivery" && (
        <>
          <div className="dp-card">
            <div className="dp-row">
              <b>Live location</b>
              <span className={`track-live ${gps.state === "sharing" || sim.on ? "" : "stale"}`}>
                {sim.on ? "Demo route running" : gps.state === "sharing" ? "Sharing" : gps.state === "error" ? "Not sharing" : "Starting…"}
              </span>
            </div>
            {gps.state === "error" && <small className="field-error">{gps.msg}</small>}
            {gps.state === "warn" && <small className="muted">Last update didn't send ({gps.msg}). Retrying automatically.</small>}
            {gps.lastSent && <small className="muted">Last sent {new Date(gps.lastSent).toLocaleTimeString("en-IN")}. Keep this page open while delivering.</small>}
            {simAllowed && (
              <div>
                {sim.on
                  ? <button className="btn btn-outline btn-sm" onClick={stopSim}>Stop demo ({sim.progress}%)</button>
                  : <button className="btn btn-outline btn-sm" onClick={startSim}>▶ Simulate route (demo)</button>}
                <small className="muted block">Demo mode drives a fake route to the customer so tracking can be shown without moving. The customer sees a "Demo route" tag.</small>
              </div>
            )}
          </div>

          <div className="dp-card">
            <b>Customer's delivery code</b>
            <small className="muted">Ask the customer for the 6-digit code shown in their app. Never share it.</small>
            <input className="ctl dp-otp" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*" maxLength={6} placeholder="••••••" aria-label="Delivery code" value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, ""))} disabled={locked} />
            {locked && <small className="field-error">Too many wrong codes. Contact SmartCart support to reset it.</small>}
            <button className="btn btn-primary dp-big" disabled={busy || otp.length !== 6 || locked} onClick={deliver}>{busy ? "Checking…" : "Confirm delivery"}</button>
          </div>
        </>
      )}

      {s.status === "delivered" && <div className="dp-card"><b className="good">✅ Delivered{s.delivered_at ? ` at ${new Date(s.delivered_at).toLocaleTimeString("en-IN")}` : ""}</b></div>}
    </>
  );
}
