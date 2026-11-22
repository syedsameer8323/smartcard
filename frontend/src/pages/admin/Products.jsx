import { useState } from "react";
import { useOutletContext } from "react-router-dom";
import Icon from "../../components/Icon.jsx";
import ProductImage from "../../components/ProductImage.jsx";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Pagination, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync, useDebounced } from "../../utils/hooks.js";
import { money } from "../../utils/format.js";

const FILTERS = [["", "All"], ["visible", "Live"], ["hidden", "Hidden by admin"], ["inactive", "Seller hid"], ["low", "Low stock"], ["out", "Sold out"]];

export default function Products() {
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const [q, setQ] = useState("");
  const dq = useDebounced(q);
  const [state, setState] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState([]);
  const [action, setAction] = useState(null); // { kind: "hide" | "delete", products: [...] }
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const res = useAsync(() => adminApi.products({ q: dq, state, page }), [dq, state, page]);
  const rows = res.data?.results || [];

  const finish = (msg) => { toast.success(msg); setAction(null); setReason(""); setSelected([]); res.reload(); };
  const fail = (e) => toast.error(errorText(e));
  const run = async (fn, msg) => { setBusy(true); try { await fn(); finish(msg); } catch (e) { fail(e); } finally { setBusy(false); } };
  const restore = (p) => run(() => adminApi.moderateProduct(p.id, { hidden: false }), "Product restored");
  const toggleRow = (id) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const confirmHide = () => {
    const ids = action.products.map((p) => p.id);
    return ids.length === 1 ? run(() => adminApi.moderateProduct(ids[0], { hidden: true, reason }), "Product hidden")
      : run(() => adminApi.bulkModerate({ ids, hidden: true, reason }), `${ids.length} products hidden`);
  };

  return (
    <>
      <PageHeader title="Products" subtitle="Every listing on the marketplace" actions={isSuper && selected.length > 0 && <button className="btn btn-outline" onClick={() => { setReason(""); setAction({ kind: "hide", products: rows.filter((r) => selected.includes(r.id)) }); }}>Hide {selected.length} selected</button>} />
      <section className="panel flush">
        <div className="toolbar">
          <div className="search-box"><Icon name="search" size={18} /><input type="search" placeholder="Search product or seller…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search products" /></div>
          <div className="seg" role="tablist">{FILTERS.map(([v, l]) => <button key={v} role="tab" aria-selected={state === v} className={state === v ? "on" : ""} onClick={() => { setState(v); setPage(1); }}>{l}</button>)}</div>
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load products" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="box" title="No products found" text="Try a different search or filter." />
          : <div className="table-wrap"><table className="table">
            <thead><tr>{isSuper && <th />}<th>Product</th><th>Seller</th><th>Price</th><th>Stock</th><th>Status</th><th /></tr></thead>
            <tbody>{rows.map((p) => (
              <tr key={p.id}>
                {isSuper && <td><input type="checkbox" checked={selected.includes(p.id)} onChange={() => toggleRow(p.id)} aria-label={`Select ${p.name}`} /></td>}
                <td><div className="cell-product"><div className="thumb-sm"><ProductImage product={p} /></div><div><b>{p.name}</b><small className="muted">{p.category_name || "Uncategorized"}</small></div></div></td>
                <td>{p.seller_name}<span className="adm-sub">{p.seller_email}</span></td>
                <td>{money(p.price)}</td>
                <td>{p.stock}</td>
                <td>{p.admin_hidden ? <span className="status adm-s-blocked" title={p.admin_hidden_reason}>Hidden by admin</span> : p.is_active ? <span className="status adm-s-active">Live</span> : <span className="status adm-s-pending">Seller hid</span>}</td>
                <td>{isSuper && <div className="adm-actions">
                  {p.admin_hidden ? <button className="btn btn-outline btn-sm" disabled={busy} onClick={() => restore(p)}>Restore</button>
                    : <button className="btn btn-outline btn-sm" onClick={() => { setReason(""); setAction({ kind: "hide", products: [p] }); }}>Hide</button>}
                  <button className="icon-btn danger" aria-label={`Delete ${p.name}`} onClick={() => setAction({ kind: "delete", products: [p] })}><Icon name="trash" size={18} /></button>
                </div>}</td>
              </tr>
            ))}</tbody>
          </table></div>}
        {res.data && <div className="pad"><Pagination page={page} count={res.data.count} pageSize={10} onChange={setPage} /></div>}
      </section>

      {action?.kind === "hide" && <ConfirmModal title={action.products.length === 1 ? `Hide ${action.products[0].name}?` : `Hide ${action.products.length} products?`} message="Customers will no longer see it. The seller is shown your reason and cannot undo this." confirmLabel="Hide from store" busy={busy} confirmDisabled={!reason.trim()} onClose={() => setAction(null)} onConfirm={confirmHide}>
        <div className="adm-field"><label htmlFor="hide-reason">Reason</label><textarea id="hide-reason" className="ctl" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
      </ConfirmModal>}
      {action?.kind === "delete" && <ConfirmModal title={`Delete ${action.products[0].name}?`} message="This removes the listing for good. Past orders keep their own copy of the details." confirmLabel="Delete product" busy={busy} onClose={() => setAction(null)} onConfirm={() => run(() => adminApi.deleteProduct(action.products[0].id), "Product deleted")} />}
    </>
  );
}
