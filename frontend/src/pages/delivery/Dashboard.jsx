import { useEffect } from "react";
import { Link, useOutletContext } from "react-router-dom";
import AreaCard from "../../components/AreaCard.jsx";
import PickupCard from "../../components/PickupCard.jsx";
import Spinner from "../../components/Spinner.jsx";
import { deliveryApi } from "../../services/shop.js";
const rs = (n) => `₹${Math.round(Number(n || 0)).toLocaleString("en-IN")}`;
import { useAsync } from "../../utils/hooks.js";

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };
const LABEL = { assigned: ["Ready to pick up", ""], out_for_delivery: ["On the way", ""] };

function Job({ s, hero = false }) {
  const [label] = LABEL[s.status] || [s.status];
  return (
    <Link to={`/delivery/shipments/${s.id}`} className={`rd-card rd-job ${hero ? "rd-hero" : ""}`}>
      <div className="rd-row"><b>{s.order_code}</b><span className={`rd-pill ${hero ? "" : s.status === "out_for_delivery" ? "" : "warn"}`}>{label}</span></div>
      <span>{s.customer.name} · {s.items.reduce((n, i) => n + i.quantity, 0)} item{s.items.reduce((n, i) => n + i.quantity, 0) === 1 ? "" : "s"}</span>
      {s.status === "assigned" && <small className="muted">🏬 Pick up from <b>{s.pickup_details?.name}</b>: {s.pickup_details?.address || "address not set"}</small>}
      <small className="muted">📍 Drop: {s.drop_details?.address || s.destination_address}</small>
      {s.payment.collect_cash && <div className="rd-cash">Collect ₹{s.payment.collect_cash} in cash</div>}
      {hero && <span className="rd-btn light block big">{s.status === "out_for_delivery" ? "Continue delivery" : "Open route"} →</span>}
    </Link>
  );
}

export default function RiderHome() {
  const { me, reloadMe } = useOutletContext();
  const list = useAsync(() => deliveryApi.shipments(), []);
  const stats = useAsync(() => deliveryApi.stats(), []);
  const pickups = useAsync(() => deliveryApi.pickups(), []);

  useEffect(() => {
    const t = window.setInterval(() => { if (!document.hidden) { list.reload(); stats.reload(); pickups.reload(); } }, 20000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const active = list.data?.active || [];
  const current = active.find((s) => s.status === "out_for_delivery") || active[0];
  const queue = active.filter((s) => s !== current);
  const t = stats.data?.today;
  const returns = pickups.data?.active || [];

  return (
    <>
      <div><small className="muted">{new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}</small>
        <h1>{greeting()}, {me.name?.split(" ")[0]} 👋</h1></div>

      <div className="rd-tiles" aria-label="Today">
        <div className="rd-tile"><b>{t ? t.deliveries : "–"}</b><small>Delivered today</small></div>
        <div className="rd-tile"><b>{t ? rs(t.earnings) : "–"}</b><small>Earned today</small></div>
        <div className="rd-tile"><b>{t ? rs(t.cash) : "–"}</b><small>Cash collected</small></div>
      </div>

      {!me.area_set && <AreaCard me={me} onSaved={reloadMe} highlight />}

      {!me.is_available && <div className="rd-card"><b>You're off duty</b><small className="muted">Turn on duty (top right) so sellers can assign parcels to you.</small></div>}

      {returns.length > 0 && <>
        <h2>Return pickups · {returns.length}</h2>
        <div className="rd-list">{returns.map((p) => <PickupCard key={p.id} p={p} onChanged={() => { pickups.reload(); stats.reload(); }} />)}</div>
      </>}

      {list.error ? <div className="rd-card"><b className="rd-err">Couldn't load deliveries</b><small className="muted">{list.error}</small><button className="rd-btn soft" onClick={list.reload}>Try again</button></div>
        : list.loading && !list.data ? <div className="rd-empty"><Spinner /></div>
        : !current ? (returns.length > 0 ? null : <div className="rd-card rd-empty"><span>🛵</span><b>No deliveries right now</b><small>New parcels show up here as soon as a seller or admin assigns them to you.</small></div>)
        : (
          <>
            <h2>Current delivery</h2>
            <Job s={current} hero />
            {queue.length > 0 && <><h2>Up next · {queue.length}</h2><div className="rd-list">{queue.map((s) => <Job key={s.id} s={s} />)}</div></>}
          </>
        )}
    </>
  );
}
