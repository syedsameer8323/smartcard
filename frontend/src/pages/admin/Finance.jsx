import { useState } from "react";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { money } from "../../utils/format.js";

const Stat = ({ label, value, hint }) => <div className="stat"><div><small>{label}</small><b>{value}</b>{hint && <em>{hint}</em>}</div></div>;
const fmt = (iso) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

export default function Finance() {
  const toast = useToast();
  const [tab, setTab] = useState("ledger");
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const [payPage, setPayPage] = useState(1);
  const [paying, setPaying] = useState(null);
  const [form, setForm] = useState({ amount: "", reference: "", note: "" });
  const [busy, setBusy] = useState(false);
  const ledger = useAsync(() => adminApi.finance({ q: dq, page }), [dq, page]);
  const payouts = useAsync(() => adminApi.payouts({ page: payPage }), [payPage]);
  const rows = ledger.data?.results || [];
  const s = ledger.data?.summary;

  const open = (row) => { setForm({ amount: row.balance, reference: "", note: "" }); setPaying(row); };
  const submit = async () => {
    setBusy(true);
    try {
      await adminApi.recordPayout({ profile_id: paying.id, ...form });
      toast.success("Payout recorded");
      setPaying(null);
      ledger.reload();
      payouts.reload();
    } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHeader title="Finance" subtitle="What sellers have earned, what the marketplace keeps and what is still owed" />
      {s && <div className="stat-grid">
        <Stat label="Delivered sales" value={money(s.gross)} hint={Number(s.returns) > 0 ? `after ${money(s.returns)} refunded` : undefined} />
        <Stat label="Commission kept" value={money(s.commission)} />
        <Stat label="Paid to sellers" value={money(s.paid_out)} />
        <Stat label="Still owed" value={money(s.balance)} />
      </div>}
      <section className="panel flush">
        <div className="toolbar">
          <div className="seg" role="tablist">{[["ledger", "Seller earnings"], ["payouts", "Payout history"]].map(([v, l]) => <button key={v} role="tab" aria-selected={tab === v} className={tab === v ? "on" : ""} onClick={() => setTab(v)}>{l}</button>)}</div>
          {tab === "ledger" && <div className="search-box"><input type="search" placeholder="Search seller…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search sellers" /></div>}
        </div>
        {tab === "ledger" ? (
          ledger.error ? <EmptyState icon="alert" title="Couldn't load finance data" text={ledger.error} action={<button className="btn btn-primary" onClick={ledger.reload}>Try again</button>} />
            : ledger.loading && !ledger.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
            : rows.length === 0 ? <EmptyState icon="dollar" title="No sellers yet" text="Earnings appear here once sellers deliver orders." />
            : <div className="table-wrap"><table className="table">
              <thead><tr><th>Seller</th><th>Delivered</th><th>Returns</th><th>Commission</th><th>Net</th><th>Paid out</th><th>Owed</th><th>In progress</th><th /></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.id}>
                  <td><b>{r.store_name}</b><span className="adm-sub">{r.email}</span></td>
                  <td>{money(r.gross)}</td><td>{Number(r.returns) > 0 ? `−${money(r.returns)}` : "—"}</td><td>{money(r.commission)} <span className="adm-sub">{r.commission_rate}%</span></td><td>{money(r.net)}</td>
                  <td>{money(r.paid_out)}</td><td><b>{money(r.balance)}</b></td><td>{money(r.in_progress)}</td>
                  <td><button className="btn btn-primary btn-sm" disabled={Number(r.balance) <= 0} onClick={() => open(r)}>Record payout</button></td>
                </tr>
              ))}</tbody>
            </table></div>
        ) : (
          payouts.error ? <EmptyState icon="alert" title="Couldn't load payouts" text={payouts.error} action={<button className="btn btn-primary" onClick={payouts.reload}>Try again</button>} />
            : payouts.loading && !payouts.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
            : (payouts.data?.results || []).length === 0 ? <EmptyState icon="dollar" title="No payouts recorded" text="Payouts you record will be listed here." />
            : <div className="table-wrap"><table className="table">
              <thead><tr><th>Date</th><th>Seller</th><th>Amount</th><th>Reference</th><th>Recorded by</th></tr></thead>
              <tbody>{payouts.data.results.map((p) => (
                <tr key={p.id}><td>{fmt(p.created_at)}</td><td><b>{p.seller_name}</b><span className="adm-sub">{p.seller_email}</span></td><td>{money(p.amount)}</td><td>{p.reference || "—"}{p.note && <span className="adm-sub">{p.note}</span>}</td><td>{p.created_by_name || "—"}</td></tr>
              ))}</tbody>
            </table></div>
        )}
        {tab === "ledger" && ledger.data && <div className="pad"><Pagination page={page} count={ledger.data.count} pageSize={10} onChange={setPage} /></div>}
        {tab === "payouts" && payouts.data && <div className="pad"><Pagination page={payPage} count={payouts.data.count} pageSize={10} onChange={setPayPage} /></div>}
      </section>

      {paying && <ConfirmModal title={`Payout to ${paying.store_name}`} message={`Currently owed: ${money(paying.balance)}. Record a payout only after you have actually sent the money.`} confirmLabel="Record payout" busy={busy} confirmDisabled={!form.amount} onClose={() => setPaying(null)} onConfirm={submit}>
        <div className="adm-field"><label htmlFor="po-amount">Amount (₹)</label><input id="po-amount" className="ctl" inputMode="decimal" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="po-ref">Bank reference / UTR</label><input id="po-ref" className="ctl" maxLength={120} value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="po-note">Note (optional)</label><input id="po-note" className="ctl" maxLength={300} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></div>
      </ConfirmModal>}
    </>
  );
}
