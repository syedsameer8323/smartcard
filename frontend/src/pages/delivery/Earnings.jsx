import { deliveryApi } from "../../services/shop.js";
import { useAsync } from "../../utils/hooks.js";

const rs = (n) => `₹${Math.round(Number(n || 0)).toLocaleString("en-IN")}`;
const DAY = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short" });

export default function RiderEarnings() {
  const res = useAsync(() => deliveryApi.stats(), []);
  const d = res.data;
  if (res.error) return <div className="rd-card"><b className="rd-err">Couldn't load earnings</b><button className="rd-btn soft" onClick={res.reload}>Try again</button></div>;
  if (!d) return <div className="rd-empty">Loading…</div>;
  const max = Math.max(...d.week.days.map((x) => x.earnings), 1);
  return (
    <>
      <h1>Earnings</h1>
      <div className="rd-card rd-hero">
        <small>This week</small>
        <div className="rd-eta"><b>{rs(d.week.earnings)}</b><span>from {d.week.deliveries} deliver{d.week.deliveries === 1 ? "y" : "ies"}</span></div>
        <small>You earn {rs(d.fee_per_delivery)} for every parcel you deliver.</small>
      </div>

      <div className="rd-card">
        <div className="rd-row"><h3>Last 7 days</h3><small className="muted">Earnings per day</small></div>
        <div className="rd-bars" role="img" aria-label={`Earnings per day: ${d.week.days.map((x) => `${DAY(x.date)} ${rs(x.earnings)}`).join(", ")}`}>
          {d.week.days.map((x) => (
            <div key={x.date}><em>{x.earnings ? Math.round(x.earnings) : ""}</em><span className="rd-bar"><i style={{ height: `${Math.max((x.earnings / max) * 100, x.earnings ? 6 : 3)}%`, opacity: x.earnings ? 1 : 0.25 }} /></span><small>{DAY(x.date)}</small></div>
          ))}
        </div>
      </div>

      <div className="rd-tiles">
        <div className="rd-tile"><b>{rs(d.today.earnings)}</b><small>Today · {d.today.deliveries}</small></div>
        <div className="rd-tile"><b>{rs(d.month.earnings)}</b><small>This month · {d.month.deliveries}</small></div>
        <div className="rd-tile"><b>{rs(d.all_time.earnings)}</b><small>All time · {d.all_time.deliveries}</small></div>
      </div>

      <div className="rd-card">
        <h3>Cash collected</h3>
        <div className="rd-tiles">
          <div className="rd-tile"><b>{rs(d.today.cash)}</b><small>Today</small></div>
          <div className="rd-tile"><b>{rs(d.week.cash)}</b><small>7 days</small></div>
          <div className="rd-tile"><b>{rs(d.month.cash)}</b><small>This month</small></div>
        </div>
        <small className="muted">Cash-on-delivery money you took from customers. Hand it over as SmartCart tells you.</small>
      </div>
    </>
  );
}
