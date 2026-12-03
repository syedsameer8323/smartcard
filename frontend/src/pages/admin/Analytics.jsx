import { useState } from "react";
import { AreaChart, Donut, HBars, Heatmap, StackedBars, StackedHBars, compactMoney, compactNum, dateLabel } from "../../components/Charts.jsx";
import { EmptyState, PageHeader, Skeleton } from "../../components/ui.jsx";
import { adminApi } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { money } from "../../utils/format.js";
import "../../styles/phase6.css";

const RANGES = [["7d", "Last 7 days"], ["30d", "Last 30 days"], ["12m", "Last 12 months"]];
const METRICS = [["revenue", "Sales", "var(--c1)", true], ["orders", "Orders", "var(--c2)"], ["units", "Units sold", "var(--c3)"], ["cancelled", "Cancelled items", "var(--c-bad)"]];
const STATUS = { pending: ["Pending", "var(--c7)"], confirmed: ["Confirmed", "var(--c2)"], processing: ["Processing", "var(--c4)"], shipped: ["Shipped", "var(--c5)"], out_for_delivery: ["Out for delivery", "var(--c6)"], delivered: ["Delivered", "var(--c-ok)"], cancelled: ["Cancelled", "var(--c-bad)"] };
const PAYMENTS = { cod: "Cash on delivery", razorpay: "Online (Razorpay)", online: "Online" };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const BLOCKS = ["12-3a", "3-6a", "6-9a", "9-12", "12-3p", "3-6p", "6-9p", "9-12p"];
const SPAN = { "7d": "last 7 days", "30d": "last 30 days", "12m": "last 12 months" };

function Kpi({ label, value, change, vs }) {
  return (
    <div className="an-kpi">
      <small>{label}</small>
      <b>{value}</b>
      {change === undefined ? null
        : change === null ? <span className="flat">No earlier data to compare</span>
        : change === 0 ? <span className="flat">No change {vs}</span>
        : <span className={`delta ${change > 0 ? "up" : "down"}`}>{change > 0 ? "▲" : "▼"} {Math.abs(change)}% <span className="flat">{vs}</span></span>}
    </div>
  );
}

const Card = ({ title, hint, span = "an-6", children, actions }) => (
  <section className={`panel ${span}`}>
    <div className="panel-head"><div><h3>{title}</h3>{hint && <p className="muted small">{hint}</p>}</div>{actions}</div>
    {children}
  </section>
);

export default function Analytics() {
  const [range, setRange] = useState("30d");
  const [metric, setMetric] = useState("revenue");
  const res = useAsync(() => adminApi.analytics({ range }), [range]);
  const d = res.data;

  const header = (
    <PageHeader title="Analytics" subtitle="Sales, stock and seller trends across the marketplace"
      actions={<div className="seg" role="tablist" aria-label="Time range">{RANGES.map(([v, l]) => <button key={v} role="tab" aria-selected={range === v} className={range === v ? "on" : ""} onClick={() => setRange(v)}>{l}</button>)}</div>} />
  );
  if (res.error) return <>{header}<EmptyState icon="alert" title="Couldn't load analytics" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} /></>;
  if (!d) return <>{header}<div className="an-kpis">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="sk-stat" />)}</div><Skeleton className="sk-hero" /></>;

  const g = d.granularity;
  const vs = range === "12m" ? "vs previous 12 months" : `vs previous ${range === "7d" ? "7" : "30"} days`;
  const m = METRICS.find((x) => x[0] === metric);
  const isMoney = metric === "revenue";
  const best = d.trend.reduce((a, t) => (t[metric] > a[metric] ? t : a), d.trend[0]);
  const trendLabel = `${m[1]} per ${g}, ${SPAN[range]}. Total ${isMoney ? money(d.kpis.revenue) : d.trend.reduce((a, t) => a + t[metric], 0)}. Highest: ${dateLabel(best.date, g, true)}.`;
  const catTotal = d.categories.reduce((a, c) => a + c.revenue, 0);
  const statusTotal = d.status.reduce((a, s) => a + s.count, 0);
  const stock = d.stock;
  const fin = d.finance;
  const peak = d.heatmap.flatMap((row, r) => row.map((v, c) => [v, r, c])).sort((a, b) => b[0] - a[0])[0];

  return (
    <div className={res.loading ? "an-fade" : ""}>
      {header}

      <div className="an-kpis">
        <Kpi label="Sales" value={money(d.kpis.revenue)} change={d.kpis.change.revenue} vs={vs} />
        <Kpi label="Orders" value={compactNum(d.kpis.orders)} change={d.kpis.change.orders} vs={vs} />
        <Kpi label="Units sold" value={compactNum(d.kpis.units)} change={d.kpis.change.units} vs={vs} />
        <Kpi label="Average order value" value={money(d.kpis.aov)} change={d.kpis.change.aov} vs={vs} />
      </div>

      <div className="an-grid">
        <Card span="an-12" title="Sales trend" hint={`${SPAN[range][0].toUpperCase()}${SPAN[range].slice(1)}, by ${g}. Cancelled items are not counted as sales.`}
          actions={<div className="seg an-tabs" role="tablist" aria-label="Metric">{METRICS.map(([v, l]) => <button key={v} role="tab" aria-selected={metric === v} className={metric === v ? "on" : ""} onClick={() => setMetric(v)}>{l}</button>)}</div>}>
          <AreaChart data={d.trend} gran={g} series={[{ key: metric, label: m[1], color: m[2] }]} fmt={isMoney ? compactMoney : compactNum}
            tipFmt={isMoney ? money : compactNum} label={trendLabel} />
        </Card>

        <Card span="an-5" title="Sales by category" hint="Share of sales in this period">
          <Donut items={d.categories.map((c) => ({ label: c.name, value: c.revenue }))} fmt={compactMoney} centre={{ value: compactMoney(catTotal), label: "Total sales" }}
            label={`Sales by category. ${d.categories.map((c) => `${c.name} ${compactMoney(c.revenue)}`).join(", ")}.`} />
        </Card>
        <Card span="an-7" title="Category sales over time" hint="Which categories drive each period">
          <StackedBars rows={d.category_series.rows} names={d.category_series.names} gran={g} label="Stacked sales by category over time" />
        </Card>

        <Card span="an-6" title="Top products" hint="By units sold">
          <HBars items={d.top_products.map((p) => ({ label: p.name, value: p.units, sub: `${money(p.revenue)} in sales` }))} fmt={(v) => `${compactNum(v)} sold`} color="var(--c2)" empty="No products sold in this period" />
        </Card>
        <Card span="an-6" title="Top sellers" hint="By sales value">
          <HBars items={d.top_sellers.map((s) => ({ label: s.name, value: s.revenue, sub: `${s.orders} order${s.orders === 1 ? "" : "s"} · ${s.units} unit${s.units === 1 ? "" : "s"}` }))} fmt={money} color="var(--c3)" empty="No seller sales in this period" />
        </Card>

        <Card span="an-6" title="Order status" hint="Where items are in their journey">
          <Donut items={d.status.map((s) => ({ label: (STATUS[s.status] || [s.status])[0], value: s.count, color: (STATUS[s.status] || [])[1] }))} centre={{ value: compactNum(statusTotal), label: "Items" }}
            label={`Order items by status. ${d.status.map((s) => `${(STATUS[s.status] || [s.status])[0]} ${s.count}`).join(", ")}.`} />
        </Card>
        <Card span="an-6" title="Payment methods" hint="Orders by how customers paid">
          <Donut items={d.payments.map((p) => ({ label: PAYMENTS[p.method] || p.method, value: p.orders }))} centre={{ value: compactNum(d.kpis.orders), label: "Orders" }}
            label={`Orders by payment method. ${d.payments.map((p) => `${PAYMENTS[p.method] || p.method} ${p.orders}`).join(", ")}.`} />
        </Card>
        <Card span="an-12" title="When customers order" hint="Orders by day of week and time of day">
          <Heatmap grid={d.heatmap} rowLabels={DAYS} colLabels={BLOCKS}
            label={peak && peak[0] ? `Busiest time: ${DAYS[peak[1]]} ${BLOCKS[peak[2]]} with ${peak[0]} orders.` : "No orders in this period"} />
          {peak && peak[0] > 0 && <p className="an-note">Busiest slot: {DAYS[peak[1]]} {BLOCKS[peak[2]]} ({peak[0]} order{peak[0] === 1 ? "" : "s"}). Times are in your local time zone.</p>}
        </Card>
      </div>

      <h2 className="an-section">Inventory <small>right now, not affected by the time range</small></h2>
      <div className="an-grid">
        <Card span="an-4" title="Stock health" hint={`Active products. Low = ${stock.threshold} or fewer left`}>
          <Donut items={[{ label: "Healthy", value: stock.health.healthy, color: "var(--c-ok)" }, { label: "Low stock", value: stock.health.low, color: "var(--c-warn)" }, { label: "Out of stock", value: stock.health.out, color: "var(--c-bad)" }]}
            centre={{ label: "Products", value: compactNum(stock.health.healthy + stock.health.low + stock.health.out) }}
            label={`Stock health. ${stock.health.healthy} healthy, ${stock.health.low} low, ${stock.health.out} out of stock.`} />
        </Card>
        <Card span="an-8" title="Stock value by category" hint="Units on hand x price">
          <HBars items={stock.by_category.map((c) => ({ label: c.name, value: c.value, sub: `${compactNum(c.units)} units · ${c.products} product${c.products === 1 ? "" : "s"}` }))} fmt={money} color="var(--c4)" empty="No active products" />
        </Card>
        <Card span="an-12" title="Fast sellers running low" hint="Selling quickly and likely to run out within 14 days at the current pace">
          {stock.fast_movers.length === 0 ? <p className="ch-none">Nothing is about to run out. Nice.</p> : (
            <div className="table-wrap"><table className="table">
              <thead><tr><th>Product</th><th>Seller</th><th>In stock</th><th>Sold ({SPAN[range].replace("last ", "")})</th><th>Runs out in</th></tr></thead>
              <tbody>{stock.fast_movers.map((p) => (
                <tr key={`${p.name}-${p.seller}`}><td>{p.name}</td><td>{p.seller}</td><td>{p.stock}</td><td>{p.sold}</td>
                  <td><span className={`days-left ${p.stock === 0 ? "bad" : ""}`}>{p.stock === 0 ? "Out of stock" : `~${Math.max(1, Math.round(p.days_left))} day${Math.round(p.days_left) <= 1 ? "" : "s"}`}</span></td></tr>
              ))}</tbody>
            </table></div>
          )}
        </Card>
      </div>

      {fin && (
        <>
          <h2 className="an-section">Seller earnings <small>on items delivered in this period, before returns</small></h2>
          <div className="an-kpis">
            <Kpi label="Delivered sales" value={money(fin.summary.gross)} />
            <Kpi label="Platform commission" value={money(fin.summary.commission)} />
            <Kpi label="Sellers' share" value={money(fin.summary.net)} />
          </div>
          <div className="an-grid">
            <Card span="an-7" title="Delivered sales and commission" hint={`By ${g}`}>
              <AreaChart data={fin.trend} gran={g} fmt={compactMoney} tipFmt={money} label={`Delivered sales and platform commission per ${g}`}
                series={[{ key: "gross", label: "Delivered sales", color: "var(--c2)" }, { key: "commission", label: "Commission", color: "var(--c1)", area: false }]} />
            </Card>
            <Card span="an-5" title="Earnings by seller" hint="Seller's share and commission">
              <StackedHBars items={fin.sellers.map((s) => ({ label: s.name, parts: { net: s.net, commission: s.commission } }))} fmt={money} empty="No deliveries in this period"
                parts={[{ key: "net", label: "Seller's share", color: "var(--c3)" }, { key: "commission", label: "Commission", color: "var(--c1)" }]} />
            </Card>
          </div>
        </>
      )}

      <h2 className="an-section">Growth</h2>
      <div className="an-grid">
        <Card span="an-12" title="New accounts" hint={`Customers and sellers who joined, by ${g}`}>
          <AreaChart data={d.signups} gran={g} height={210} label={`New customer and seller accounts per ${g}`}
            series={[{ key: "customers", label: "Customers", color: "var(--c2)" }, { key: "sellers", label: "Sellers", color: "var(--c5)", area: false }]} />
        </Card>
      </div>
    </div>
  );
}
