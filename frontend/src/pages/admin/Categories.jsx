import { useState } from "react";
import { useOutletContext } from "react-router-dom";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";

export default function Categories() {
  const { isSuper } = useOutletContext();
  const toast = useToast();
  const res = useAsync(() => adminApi.categories(), []);
  const rows = Array.isArray(res.data) ? res.data : res.data?.results || [];
  const [edit, setEdit] = useState(null); // { id?, name, icon }
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn, msg) => {
    setBusy(true);
    try { await fn(); toast.success(msg); setEdit(null); setRemoving(null); res.reload(); }
    catch (e) { toast.error(errorText(e)); }
    finally { setBusy(false); }
  };
  const save = () => (edit.id
    ? run(() => adminApi.updateCategory(edit.id, { name: edit.name, icon: edit.icon }), "Category updated")
    : run(() => adminApi.createCategory({ name: edit.name, icon: edit.icon }), "Category added"));

  return (
    <>
      <PageHeader title="Categories" subtitle="How products are grouped in the store" actions={isSuper && <button className="btn btn-primary" onClick={() => setEdit({ name: "", icon: "" })}>Add category</button>} />
      <section className="panel flush">
        {res.error ? <EmptyState icon="alert" title="Couldn't load categories" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : rows.length === 0 ? <EmptyState icon="list" title="No categories yet" text="Add the first one." />
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Category</th><th>Slug</th><th>Products</th><th /></tr></thead>
            <tbody>{rows.map((c) => (
              <tr key={c.id}>
                <td><b>{c.icon} {c.name}</b></td><td>{c.slug}</td><td>{c.products_count}</td>
                <td>{isSuper && <div className="adm-actions">
                  <button className="btn btn-outline btn-sm" onClick={() => setEdit({ id: c.id, name: c.name, icon: c.icon })}>Edit</button>
                  <button className="btn btn-outline btn-sm" onClick={() => setRemoving(c)}>Delete</button>
                </div>}</td>
              </tr>
            ))}</tbody>
          </table></div>}
      </section>

      {edit && <ConfirmModal title={edit.id ? "Edit category" : "Add category"} message="" confirmLabel="Save" busy={busy} confirmDisabled={!edit.name.trim()} onClose={() => setEdit(null)} onConfirm={save}>
        <div className="adm-field"><label htmlFor="cat-name">Name</label><input id="cat-name" className="ctl" maxLength={80} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="cat-icon">Emoji icon (optional)</label><input id="cat-icon" className="ctl" maxLength={8} value={edit.icon} onChange={(e) => setEdit({ ...edit, icon: e.target.value })} /></div>
      </ConfirmModal>}
      {removing && <ConfirmModal title={`Delete ${removing.name}?`} message={removing.products_count > 0 ? `${removing.products_count} product(s) still use this category. Move or remove them first.` : "This cannot be undone."} confirmLabel="Delete" busy={busy} confirmDisabled={removing.products_count > 0} onClose={() => setRemoving(null)} onConfirm={() => run(() => adminApi.deleteCategory(removing.id), "Category deleted")} />}
    </>
  );
}
