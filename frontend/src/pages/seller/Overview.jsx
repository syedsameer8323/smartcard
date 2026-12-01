import { Link } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import { EmptyState, PageHeader, Skeleton, StatusBadge } from "../../components/ui.jsx";
import { sellerApi } from "../../services/shop.js";
import { useState } from "react";
import "../../styles/phase4.css";
import { useAsync } from "../../utils/hooks.js";
import RevenueChart from "../../components/RevenueChart.jsx";
import { money, shortDate } from "../../utils/format.js";

const Stat = ({ icon, label, value, hint, tone = "indigo" }) => (
  <div className="stat"><span className={`stat-icon ${tone}`}><Icon name={icon} /></span><div><small>{label}</small><b>{value}</b>{hint && <em>{hint}</em>}</div></div>
);

const RANGES = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"], ["180", "6 months"], ["365", "1 year"], ["custom", "Custom"]];

export default function Overview() {
  const [range, setRange] = useState("7");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const params = range === "custom" ? (from || to ? { date_from: from || undefined, date_to: to || undefined } : { range: 30 }) : { range };
  const { data: s, loading, error, reload } = useAsync(() => sellerApi.stats(params), [JSON.stringify(params)]);

  const actions = <Link to="/seller/products?new=1" className="btn btn-primary"><Icon name="plus" size={17} />Add product</Link>;
  if (error) return <><PageHeader title="Overview" actions={actions} /><EmptyState icon="alert" title="Couldn't load your dashboard" text={error} action={<button className="btn btn-primary" onClick={reload}>Try again</button>} /></>;
  if (loading && !s) return <><PageHeader title="Overview" /><div className="stat-grid">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="sk-stat" />)}</div><Skeleton className="sk-hero" /></>;

  const per = s.period;
  const gran = per?.granularity || "day";
  const rangeLabel = per ? (per.days <= 7 ? "last 7 days" : `last ${per.days} days`) : "last 7 days";
  const attention = [
    s.pending > 0 && { to: "/seller/orders", icon: "truck", text: `${s.pending} order item${s.pending > 1 ? "s" : ""} waiting for confirmation`, tone: "amber" },
    s.low_stock > 0 && { to: "/seller/products?status=low", icon: "alert", text: `${s.low_stock} product${s.low_stock > 1 ? "s" : ""} running low`, tone: "amber" },
    s.out_of_stock > 0 && { to: "/seller/products?status=out", icon: "box", text: `${s.out_of_stock} product${s.out_of_stock > 1 ? "s" : ""} out of stock`, tone: "red" },
  ].filter(Boolean);

  return (
    <>
      <PageHeader title="Overview" subtitle="How your store is performing" actions={actions} />
      <div className="stat-grid">
        <Stat icon="dollar" label="Total revenue" value={money(s.revenue)} hint="Excludes cancelled" />
        <Stat icon="list" label="Orders" value={s.orders} hint={`${s.pending} to confirm`} tone="violet" />
        <Stat icon="box" label="Active products" value={s.active_products} hint={`${s.products} total`} tone="blue" />
        <Stat icon="alert" label="Needs restock" value={s.low_stock + s.out_of_stock} hint={`${s.out_of_stock} sold out`} tone="amber" />
      </div>

      <div className="ov-grid">
        <section className="panel ov-chart" aria-labelledby="ov-rev-h">
          <div className="ov-head">
            <h3 id="ov-rev-h">Revenue</h3>
            <div className="seg" role="group" aria-label="Time range">
              {RANGES.map(([v, l]) => <button key={v} className={range === v ? "on" : ""} aria-pressed={range === v} onClick={() => setRange(v)}>{l}</button>)}
            </div>
          </div>
          {range === "custom" && (
            <div className="ov-custom">
              <label>From <input className="ctl" type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
              <label>To <input className="ctl" type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
              {!from && !to && <span>Pick dates to see a custom range (showing the last 30 days).</span>}
            </div>
          )}
          <div className={`ov-body ${loading ? "is-loading" : ""}`}>
            {per && (
              <div className="ov-kpis">
                <div className="ov-kpi"><small>Revenue</small><b>{money(per.revenue)}</b>
                  {per.change_pct !== null && <span className={`delta ${per.change_pct >= 0 ? "up" : "down"}`}>{per.change_pct >= 0 ? "▲" : "▼"} {Math.abs(per.change_pct)}% vs previous period</span>}</div>
                <div className="ov-kpi"><small>Orders</small><b>{per.orders}</b></div>
                <div className="ov-kpi"><small>Units sold</small><b>{per.units}</b></div>
                <div className="ov-kpi"><small>Avg. order value</small><b>{money(per.avg_order_value)}</b></div>
              </div>
            )}
            <RevenueChart data={s.chart} granularity={gran} label={`Revenue ${gran === "day" ? "per day" : gran === "week" ? "per week" : "per month"} for the ${rangeLabel}`} />
          </div>
        </section>

        <section className="panel ov-side">
          <h3>Needs attention</h3>
          {attention.length === 0 ? <p className="muted">You're all caught up. 🎉</p> : (
            <ul className="attention">{attention.map((a) => (
              <li key={a.text}><Link to={a.to}><span className={`stat-icon sm ${a.tone}`}><Icon name={a.icon} size={16} /></span>{a.text}<Icon name="chevron" size={16} /></Link></li>
            ))}</ul>
          )}
          <h3 className="mt">Top products{per ? <small className="muted"> · {rangeLabel}</small> : ""}</h3>
          {s.top_products.length === 0 ? <p className="muted">Sales will appear here.</p> : (
            <ul className="top-list">{s.top_products.map((t, i) => (
              <li key={t.name}><span className="rank">{i + 1}</span><div className="grow"><b>{t.name}</b><small className="muted">{t.units} sold</small></div><strong>{money(t.revenue)}</strong></li>
            ))}</ul>
          )}
        </section>
      </div>

      <section className="panel">
        <div className="panel-head"><h3>Recent orders</h3><Link to="/seller/orders" className="link-arrow">View all <Icon name="chevron" size={16} /></Link></div>
        {s.recent.length === 0 ? <EmptyState icon="truck" title="No orders yet" text="Orders from customers will show up here." /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Order</th><th>Product</th><th>Customer</th><th>Date</th><th>Total</th><th>Status</th></tr></thead>
            <tbody>{s.recent.map((o) => (
              <tr key={o.id}><td><b>{o.order_code}</b></td><td>{o.name} × {o.quantity}</td><td>{o.customer}</td><td>{shortDate(o.created_at)}</td><td>{money(o.line_total)}</td><td><StatusBadge status={o.status} /></td></tr>
            ))}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}
