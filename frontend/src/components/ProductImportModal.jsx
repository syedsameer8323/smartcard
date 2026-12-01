import { useRef, useState } from "react";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { parseApiError } from "../services/api.js";
import { saveBlob } from "../services/admin.js";
import { sellerApi } from "../services/shop.js";
import "../styles/phase4.css";

const LABEL = { create: "New", update: "Update", error: "Error" };

/** Upload a CSV, check it first (nothing is saved), then import the valid rows. */
export default function ProductImportModal({ onClose, onDone }) {
  const toast = useToast();
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [result, setResult] = useState(null); // { summary, rows }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const applied = result?.summary.applied;

  const run = async (mode, f = file) => {
    setBusy(true); setError("");
    try { const { data } = await sellerApi.importProducts(f, mode); setResult(data); if (mode === "apply") onDone?.(); }
    catch (e) { setError(parseApiError(e).message || "Couldn't read that file."); setResult(null); } finally { setBusy(false); }
  };
  const pick = (e) => {
    const f = e.target.files?.[0]; e.target.value = "";
    if (!f) return;
    setFile(f); setResult(null); run("preview", f);
  };
  const template = async () => {
    try { const { data } = await sellerApi.importTemplate(); saveBlob(data, "smartcart-products-template.csv"); }
    catch (e) { toast.error(parseApiError(e).message || "Couldn't download the template."); }
  };
  const s = result?.summary;
  const shown = result?.rows.filter((r) => r.action === "error").concat(result.rows.filter((r) => r.action !== "error")).slice(0, 200) || [];

  return (
    <div className="overlay center" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal import-modal" role="dialog" aria-modal="true" aria-label="Import products from CSV">
        <h3>Import products from CSV</h3>
        <p className="import-help muted">
          Columns: <code>name</code>, <code>price</code> (required), <code>stock</code>, <code>category</code>, <code>description</code>, <code>images</code> (URLs separated by <code>|</code>),
          {" "}<code>options</code> (like <code>S:10|M:5</code>), <code>active</code> (yes/no) and <code>id</code>. A row whose <code>id</code> or name matches one of your products
          updates it (blank cells keep the current value); otherwise it creates a new product. Up to 500 rows.
        </p>
        <div className="import-drop">
          <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={pick} />
          <button type="button" className="btn btn-primary" onClick={() => input.current?.click()} disabled={busy}>{file ? "Choose a different file" : "Choose CSV file"}</button>
          <button type="button" className="btn btn-outline" onClick={template}>Download template</button>
          {file && <span className="muted">{file.name}</span>}
        </div>
        {busy && <p><Spinner /> {applied === false || !result ? "Checking your file…" : "Importing…"}</p>}
        {error && <p className="field-error" role="alert">{error}</p>}
        {s && (
          <>
            <div className="import-sum" role="status">
              {applied ? <span className="ok">{s.saved} saved</span> : <><span className="ok">{s.create} new</span><span>{s.update} to update</span></>}
              {s.errors > 0 && <span className="bad">{s.errors} with errors{applied ? " (not saved)" : " (will be skipped)"}</span>}
            </div>
            <div className="import-rows">
              <table>
                <thead><tr><th>Row</th><th>Product</th><th>Result</th></tr></thead>
                <tbody>{shown.map((r) => (
                  <tr key={r.line}><td>{r.line}</td><td>{r.name || "—"}</td>
                    <td>{r.action === "error" ? <span className="err">{r.errors.join(" ")}</span> : applied ? (r.saved ? "Saved" : LABEL[r.action]) : LABEL[r.action]}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </>
        )}
        <div className="modal-actions">
          <button type="button" className="btn btn-outline" onClick={onClose} disabled={busy}>{applied ? "Close" : "Cancel"}</button>
          {s && !applied && <button type="button" className="btn btn-primary" disabled={busy || s.create + s.update === 0} onClick={() => run("apply")}>
            Import {s.create + s.update} product{s.create + s.update === 1 ? "" : "s"}</button>}
        </div>
      </div>
    </div>
  );
}
