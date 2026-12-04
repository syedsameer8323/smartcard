import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import Spinner from "../../components/Spinner.jsx";
import MapView from "../../components/MapView.jsx";
import { useToast } from "../../components/Toast.jsx";
import { parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import { buildRoute, offsetPoint } from "../../utils/route.js";
import { distM, distToRoute, fmtDist, fmtTime, nearestIndex, pathLength, turnIcon } from "../../utils/nav.js";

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
  const [route, setRoute] = useState(null);
  const [routeMsg, setRouteMsg] = useState("");
  const [showSteps, setShowSteps] = useState(false);
  const routeFetch = useRef({ at: 0, pos: null, off: 0 });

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

  const activeStatus = s?.status === "assigned" || s?.status === "out_for_delivery";

  // One quick look at where the partner is, so the route can start from there before the delivery begins.
  useEffect(() => {
    if (s?.status !== "assigned" || here || !navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition((p) => setHere({ lat: p.coords.latitude, lng: p.coords.longitude }), () => {}, { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 });
  }, [s?.status, here]);

  const fetchRoute = useCallback(async (pos) => {
    routeFetch.current = { at: Date.now(), pos, off: 0 };
    try {
      const { data } = await deliveryApi.route(id, pos ? { lat: pos.lat, lng: pos.lng } : undefined);
      setRoute(data);
      setRouteMsg("");
    } catch (e) {
      setRouteMsg(parseApiError(e).message);
    }
  }, [id]);

  // (Re)build the route when the delivery changes stage, and keep it fresh while the partner drives.
  useEffect(() => { if (activeStatus) fetchRoute(here); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [s?.status, activeStatus, fetchRoute]);
  useEffect(() => {
    if (!route || !here || !activeStatus) return;
    const rf = routeFetch.current;
    const now = Date.now();
    if (!rf.pos) { fetchRoute(here); return; } // the first fix arrived after the route was built from the pickup point: redo it from here
    if (now - rf.at < 20000) return;
    const off = distToRoute([here.lat, here.lng], route.geometry) > 120;
    rf.off = off ? rf.off + 1 : 0;
    const moved = rf.pos ? distM([here.lat, here.lng], [rf.pos.lat, rf.pos.lng]) : Infinity;
    if (rf.off >= 2 || moved > 500 || now - rf.at > 90000) fetchRoute(here);
  }, [here, route, activeStatus, fetchRoute]);

  const geometry = route?.geometry;
  const progress = useMemo(() => {
    if (!geometry?.length) return null;
    const idx = here ? nearestIndex([here.lat, here.lng], geometry) : 0;
    const left = pathLength(geometry, idx);
    const frac = route.distance_m ? Math.min(1, left / route.distance_m) : 1;
    const steps = route.steps.map((st) => ({ ...st, gi: st.lat == null ? 0 : nearestIndex([st.lat, st.lng], geometry) }));
    const next = steps.find((st) => st.gi > idx && st.type !== "depart") || steps[steps.length - 1];
    return { idx, steps, next, meters: here ? left : route.distance_m, seconds: here ? route.duration_s * frac : route.duration_s };
  }, [geometry, route, here]);

  const markers = useMemo(() => {
    if (!s) return [];
    const list = [];
    if (s.destination) list.push({ key: "d", ...s.destination, kind: "destination", label: "Customer" });
    if (s.pickup && s.status === "assigned") list.push({ key: "p", ...s.pickup, kind: "pickup", label: "Pickup" });
    if (here && activeStatus) list.push({ key: "me", ...here, kind: "partner", label: "You" });
    return list;
  }, [s, here, activeStatus]);

  if (error && !s) return <div className="rd-card rd-empty"><span>⚠️</span><b>Couldn't open this delivery</b><small>{error}</small><Link className="rd-btn soft" to="/delivery">Back to deliveries</Link></div>;
  if (!s) return <div className="rd-empty"><Spinner /></div>;

  const locked = s.otp_attempts >= 5;
  const toPickup = route?.stage === "to_pickup";
  const fallbackNav = s.destination ? `https://www.google.com/maps/dir/?api=1&destination=${s.destination.lat},${s.destination.lng}&travelmode=driving` : null;
  const navUrl = route?.google_maps_url || fallbackNav;

  return (
    <>
      <div className="rd-row">
        <Link to="/delivery" className="rd-btn line sm">← Deliveries</Link>
        <span className={`rd-pill ${s.status === "delivered" ? "" : s.status === "out_for_delivery" ? "" : "warn"}`}>{s.status === "assigned" ? "Ready to pick up" : s.status === "out_for_delivery" ? "On the way" : s.status === "delivered" ? "Delivered" : s.status}</span>
      </div>
      <div><h1 style={{ margin: 0 }}>{s.order_code}</h1><small className="muted">{s.items.map((i) => `${i.name} ×${i.quantity}`).join(", ")}</small></div>

      {markers.length > 0 && <MapView markers={markers} route={route?.geometry || []} height={300} fitKey={`${s.id}-${s.status}-${route ? "r" : ""}`} />}

      {activeStatus && (
        <div className="rd-card">
          {!route && !routeMsg && <div className="rd-row"><span className="muted"><Spinner /> Finding the best route…</span></div>}
          {routeMsg && <small className="muted">{routeMsg}</small>}
          {route && progress && (
            <>
              <div className="rd-eta"><b>{fmtTime(progress.seconds)}</b><span className="muted">{fmtDist(progress.meters)} · {toPickup ? "to the pickup point, then the customer" : "to the customer"}</span></div>
              {route.provider === "estimate" && <small className="muted">Live road directions are unavailable, so this is a rough straight-line estimate. Use Google Maps for the exact route.</small>}
              {progress.next && route.provider !== "estimate" && (
                <div className="rd-nextturn" aria-live="polite">
                  <span className="ico" aria-hidden="true">{turnIcon(progress.next.type, progress.next.modifier)}</span>
                  <div><b>{progress.next.instruction}</b><small>{here && progress.next.lat != null ? `In ${fmtDist(distM([here.lat, here.lng], [progress.next.lat, progress.next.lng]))}` : `${fmtDist(progress.next.distance_m)} ahead`}</small></div>
                </div>
              )}
            </>
          )}
          <div className="rd-row" style={{ flexWrap: "nowrap" }}>
            {navUrl && <a className="rd-btn big" style={{ flex: 1 }} href={navUrl} target="_blank" rel="noreferrer">🧭 Open in Google Maps</a>}
            <button className="rd-btn soft big" aria-label="Refresh route" onClick={() => fetchRoute(here)}>↻</button>
          </div>
          {!here && <small className="muted">Allow location so directions start from where you are.</small>}
          {progress && progress.steps.length > 0 && route.provider !== "estimate" && (
            <>
              <button className="rd-btn line sm" onClick={() => setShowSteps((v) => !v)} aria-expanded={showSteps}>{showSteps ? "Hide" : "Show"} all turns ({progress.steps.length})</button>
              {showSteps && <ol className="rd-steps">{progress.steps.map((st, i) => <li key={i} className={st.gi <= progress.idx && i < progress.steps.length - 1 ? "done" : ""}><span aria-hidden="true">{turnIcon(st.type, st.modifier)}</span>{st.instruction}<small>{fmtDist(st.distance_m)}</small></li>)}</ol>}
            </>
          )}
        </div>
      )}

      <div className="rd-card">
        <h3>Deliver to</h3>
        <b>{s.customer.name}</b>
        <small className="muted">📍 {s.destination_address}</small>
        {s.customer.instructions && <small>📝 {s.customer.instructions}</small>}
        {s.payment.collect_cash && <div className="rd-cash">Collect ₹{s.payment.collect_cash} in cash at the door</div>}
        <a className="rd-btn soft" href={`tel:${s.customer.phone}`}>📞 Call customer</a>
        {s.status === "assigned" && s.pickup_address && <small className="muted">Pickup from: {s.pickup_address}</small>}
      </div>

      {s.status === "assigned" && (
        <button className="rd-btn big block" disabled={busy} onClick={() => act(() => deliveryApi.start(id), "Delivery started. Sharing your live location.")}>
          {busy ? "Starting…" : "I've picked it up. Start delivery"}
        </button>
      )}

      {s.status === "out_for_delivery" && (
        <>
          <div className="rd-card">
            <div className="rd-row">
              <b>Live location</b>
              <span className={`track-live ${gps.state === "sharing" || sim.on ? "" : "stale"}`}>
                {sim.on ? "Demo route running" : gps.state === "sharing" ? "Sharing" : gps.state === "error" ? "Not sharing" : "Starting…"}
              </span>
            </div>
            {gps.state === "error" && <small className="rd-err">{gps.msg}</small>}
            {gps.state === "warn" && <small className="muted">Last update didn't send ({gps.msg}). Retrying automatically.</small>}
            {gps.lastSent && <small className="muted">Last sent {new Date(gps.lastSent).toLocaleTimeString("en-IN")}. Keep this page open while delivering.</small>}
            {simAllowed && (
              <div>
                {sim.on
                  ? <button className="rd-btn line sm" onClick={stopSim}>Stop demo ({sim.progress}%)</button>
                  : <button className="rd-btn line sm" onClick={startSim}>▶ Simulate route (demo)</button>}
                <small className="muted" style={{ display: "block", marginTop: ".3rem" }}>Demo mode drives a fake route to the customer so tracking can be shown without moving. The customer sees a "Demo route" tag.</small>
              </div>
            )}
          </div>

          <div className="rd-card">
            <h3>Customer's delivery code</h3>
            <small className="muted">Ask the customer for the 6-digit code shown in their app. Never share it.</small>
            <input className="rd-input" style={{ font: "700 1.6rem var(--font-body)", letterSpacing: ".5rem", textAlign: "center" }} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]*" maxLength={6} placeholder="••••••" aria-label="Delivery code" value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, "").slice(0, 6))} />
            {locked && <small className="rd-err">Too many wrong codes. Contact SmartCart support to reset it.</small>}
            <button className="rd-btn big block" disabled={busy || otp.length !== 6 || locked} onClick={deliver}>{busy ? "Checking…" : "Confirm delivery"}</button>
          </div>
        </>
      )}

      {s.status === "delivered" && <div className="rd-card"><b>✅ Delivered{s.delivered_at ? ` at ${new Date(s.delivered_at).toLocaleTimeString("en-IN")}` : ""}</b><Link className="rd-btn soft" to="/delivery">Back to deliveries</Link></div>}
    </>
  );
}
