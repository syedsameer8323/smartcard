import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";

const BLANK = { pincodes: "", city: "", state: "", min_days: 2, max_days: 4, cod_available: true };

export default function ServiceAreas() {
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.serviceAreas({ q: dq || undefined, page }), [dq, page]);
  useEffect(() => { setPage(1); }, [dq]);
  const rows = res.data?.results || [];

  const run = async (fn, msg) => {
    setBusy(true);
    try { const out = await fn(); toast.success(typeof msg === "function" ? msg(out?.data) : msg); setAdding(null); setRemoving(null); res.reload(); }
    catch (e) { toast.error(errorText(e)); } finally { setBusy(false); }
  };
  const patch = (a, body) => run(() => adminApi.updateServiceArea(a.id, body), "Saved");
  const num = (k) => (e) => setAdding({ ...adding, [k]: e.target.value === "" ? "" : Number(e.target.value) });

  return (
    <>
      <PageHeader title="Delivery areas" subtitle="PIN codes you deliver to. While the list is empty, every PIN code is accepted with a default 4–6 day estimate."
        actions={isSuper && <button className="btn btn-primary" onClick={() => setAdding({ ...BLANK })}>Add PIN codes</button>} />
      <section className="panel flush">
        <div className="toolbar"><input className="ctl" type="search" placeholder="Search PIN, city or state…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search delivery areas" style={{ maxWidth: 320 }} /></div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load delivery areas" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="truck" title="No delivery areas" text="Add PIN codes to limit delivery to the areas you serve." />
          : <div className="table-wrap"><table className={`table ${res.loading ? "dim" : ""}`}>
            <thead><tr><th>PIN code</th><th>City / State</th><th>Delivery time</th><th>COD</th><th>Active</th><th /></tr></thead>
            <tbody>{rows.map((a) => (
              <tr key={a.id}>
                <td><b>{a.pincode}</b></td><td>{[a.city, a.state].filter(Boolean).join(", ") || "—"}</td><td>{a.min_days}–{a.max_days} days</td>
                <td><input type="checkbox" className="switch" checked={a.cod_available} disabled={!isSuper || busy} onChange={() => patch(a, { cod_available: !a.cod_available })} aria-label={`Cash on delivery for ${a.pincode}`} /></td>
                <td><input type="checkbox" className="switch" checked={a.is_active} disabled={!isSuper || busy} onChange={() => patch(a, { is_active: !a.is_active })} aria-label={`Active: ${a.pincode}`} /></td>
                <td>{isSuper && <button className="btn btn-outline btn-sm" onClick={() => setRemoving(a)}>Delete</button>}</td>
              </tr>))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>

      {adding && <ConfirmModal title="Add PIN codes" message="Paste one or many PIN codes separated by commas, spaces or new lines. Existing ones are skipped." confirmLabel="Add" busy={busy} confirmDisabled={!adding.pincodes.trim()}
        onClose={() => setAdding(null)} onConfirm={() => run(() => adminApi.addServiceAreas(adding), (d) => `Added ${d?.added ?? 0}${d?.skipped ? `, skipped ${d.skipped} existing` : ""}`)}>
        <div className="adm-field"><label htmlFor="sa-pins">PIN codes</label><textarea id="sa-pins" className="ctl" rows={4} value={adding.pincodes} onChange={(e) => setAdding({ ...adding, pincodes: e.target.value })} placeholder="500001, 500002, 500003" /></div>
        <div className="adm-field"><label htmlFor="sa-city">City (optional)</label><input id="sa-city" className="ctl" maxLength={100} value={adding.city} onChange={(e) => setAdding({ ...adding, city: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="sa-state">State (optional)</label><input id="sa-state" className="ctl" maxLength={100} value={adding.state} onChange={(e) => setAdding({ ...adding, state: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="sa-min">Earliest / latest delivery (days)</label>
          <div className="adm-actions"><input id="sa-min" className="ctl" type="number" min="0" max="30" value={adding.min_days} onChange={num("min_days")} aria-label="Earliest days" /><input className="ctl" type="number" min="0" max="30" value={adding.max_days} onChange={num("max_days")} aria-label="Latest days" /></div></div>
        <label className="switch-row"><b>Cash on delivery available</b><input type="checkbox" className="switch" checked={adding.cod_available} onChange={(e) => setAdding({ ...adding, cod_available: e.target.checked })} /></label>
      </ConfirmModal>}
      {removing && <ConfirmModal title={`Delete ${removing.pincode}?`} message="Customers in this PIN code will no longer be able to order." confirmLabel="Delete" busy={busy} onClose={() => setRemoving(null)} onConfirm={() => run(() => adminApi.deleteServiceArea(removing.id), "PIN code removed")} />}
    </>
  );
}
