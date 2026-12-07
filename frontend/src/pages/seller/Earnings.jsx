import { useEffect, useState } from "react";
import ExportMenu from "../../components/ExportMenu.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { useToast } from "../../components/Toast.jsx";
import { parseApiError } from "../../services/api.js";
import { saveBlob } from "../../services/admin.js";
import { sellerApi } from "../../services/shop.js";
import { money, shortDate } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";
import "../../styles/phase4.css";

const Stat = ({ label, value, hint, tone }) => (
  <div className="stat"><div><small>{label}</small><b className={tone}>{value}</b>{hint && <em>{hint}</em>}</div></div>
);
const iso = (d) => d.toISOString().slice(0, 10);
const PRESETS = [["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last year"], ["all", "All time"], ["custom", "Custom"]];

export default function Earnings() {
  const toast = useToast();
  const [tab, setTab] = useState("earnings");
  const [preset, setPreset] = useState("30");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [ppage, setPpage] = useState(1);
  const [exporting, setExporting] = useState("");

  const range = (() => {
    if (preset === "all") return {};
    if (preset === "custom") return { date_from: from || undefined, date_to: to || undefined };
    return { date_from: iso(new Date(Date.now() - (Number(preset) - 1) * 86400000)) };
  })();
  const key = JSON.stringify(range);
  const summary = useAsync(() => sellerApi.earnings(range), [key]);
  const items = useAsync(() => sellerApi.earningItems({ ...range, page }), [key, page]);
  const payouts = useAsync(() => sellerApi.payouts({ page: ppage }), [ppage]);
  useEffect(() => { setPage(1); }, [key]);

  const a = summary.data?.account;
  const p = summary.data?.period;
  const rows = items.data?.results || [];

  const exportAs = async (fmt) => {
    setExporting(fmt);
    try { const { data } = await sellerApi.exportEarnings({ ...range, file_format: fmt }); saveBlob(data, `my-earnings.${fmt}`); }
    catch (e) { toast.error(parseApiError(e).message || "Couldn't export"); } finally { setExporting(""); }
  };

  return (
    <>
      <PageHeader title="Earnings" subtitle="What you've sold, what the marketplace keeps, and what you've been paid"
        actions={<ExportMenu label="Export" busy={exporting} onExport={exportAs} />} />
      {summary.error ? <EmptyState icon="alert" title="Couldn't load your earnings" text={summary.error} action={<button className="btn btn-primary" onClick={summary.reload}>Try again</button>} />
        : !a ? <div className="stat-grid">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="sk-stat" />)}</div>
        : (
          <>
            <div className="stat-grid">
              <Stat label="Available balance" value={money(a.balance)} hint="Earned and not yet paid out" tone="good" />
              <Stat label="Paid out so far" value={money(a.paid_out)} hint="Recorded by the marketplace" />
              <Stat label="In progress" value={money(a.in_progress)} hint="Orders not delivered yet" />
              <Stat label="Commission rate" value={`${Number(a.commission_rate)}%`} hint="Taken from delivered sales" />
            </div>
            <p className="muted earn-note">Earnings count only <b>delivered</b> items. Returns that were refunded are taken off your sales before commission. Delivery is arranged and paid for by SmartCart, so customers pay no shipping. Your balance is what's left after commission{Number(a.delivery_fees) > 0 ? ", the SmartCart delivery fee" : ""} and payouts.</p>
          </>
        )}

      <section className="panel flush">
        <div className="toolbar">
          <div className="seg" role="tablist">{[["earnings", "Earnings"], ["payouts", "Payouts"]].map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}</button>)}</div>
          {tab === "earnings" && (
            <div className="earn-range">
              <select className="ctl" value={preset} onChange={(e) => setPreset(e.target.value)} aria-label="Period">{PRESETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
              {preset === "custom" && <><input className="ctl" type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} aria-label="From date" /><input className="ctl" type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} aria-label="To date" /></>}
            </div>
          )}
        </div>

        {tab === "earnings" ? (
          <>
            {p && <div className="earn-period">
              <span><b>{p.orders}</b> orders · <b>{p.units}</b> units</span>
              <span>Sales <b>{money(p.sales)}</b></span>
              {Number(p.returned) > 0 && <span>Refunded <b>−{money(p.returned)}</b></span>}
              <span>Commission <b>−{money(p.commission)}</b></span>
              {Number(p.delivery_fees) > 0 && <span>SmartCart delivery <b>−{money(p.delivery_fees)}</b></span>}
              <span>You keep <b className="good">{money(p.net)}</b></span>
            </div>}
            {items.error ? <EmptyState icon="alert" title="Couldn't load" text={items.error} action={<button className="btn btn-primary" onClick={items.reload}>Try again</button>} />
              : items.loading && !items.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
              : rows.length === 0 ? <EmptyState icon="dollar" title="No delivered sales in this period" text="Earnings appear here once an item is delivered." />
              : <div className="table-wrap"><table className={`table ${items.loading ? "dim" : ""}`}>
                <thead><tr><th>Delivered</th><th>Order</th><th>Item</th><th className="right">Sale</th><th className="right">Refunded</th><th className="right">Commission</th><th className="right">You keep</th></tr></thead>
                <tbody>{rows.map((r) => (
                  <tr key={r.id}><td>{r.delivered_at ? shortDate(r.delivered_at) : "—"}</td><td><b>{r.order_code}</b></td><td>{r.name} <span className="muted">× {r.quantity}</span></td>
                    <td className="right">{money(r.line_total)}</td><td className="right">{Number(r.returned) > 0 ? `−${money(r.returned)}` : "—"}</td>
                    <td className="right">−{money(r.commission)}</td><td className="right"><b>{money(r.net)}</b></td></tr>
                ))}</tbody>
              </table></div>}
            {items.data && <div className="pad"><Pagination page={page} count={items.data.count} pageSize={10} onChange={setPage} /></div>}
          </>
        ) : (
          <>
            {payouts.error ? <EmptyState icon="alert" title="Couldn't load payouts" text={payouts.error} action={<button className="btn btn-primary" onClick={payouts.reload}>Try again</button>} />
              : payouts.loading && !payouts.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
              : (payouts.data?.results || []).length === 0 ? <EmptyState icon="dollar" title="No payouts yet" text="When the marketplace pays you, each payment is listed here with its reference." />
              : <div className="table-wrap"><table className="table">
                <thead><tr><th>Date</th><th>Reference</th><th>Note</th><th className="right">Amount</th></tr></thead>
                <tbody>{payouts.data.results.map((r) => <tr key={r.id}><td>{shortDate(r.created_at)}</td><td>{r.reference || "—"}</td><td>{r.note || "—"}</td><td className="right"><b>{money(r.amount)}</b></td></tr>)}</tbody>
              </table></div>}
            {payouts.data && <div className="pad"><Pagination page={ppage} count={payouts.data.count} pageSize={10} onChange={setPpage} /></div>}
          </>
        )}
      </section>
    </>
  );
}
