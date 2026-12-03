import "../styles/phase5.css";

export const EXPORT_FORMATS = [["xlsx", "Excel"], ["pdf", "PDF"], ["csv", "CSV"]];

/** Three download buttons. `onExport(format)` does the download; `busy` is the format being prepared (or ""/true). */
export default function ExportMenu({ onExport, busy = "", label = "Download" }) {
  return (
    <div className="export-menu" role="group" aria-label={label || "Download"}>
      {label && <small className="muted">{label}</small>}
      {EXPORT_FORMATS.map(([fmt, name]) => (
        <button key={fmt} type="button" className="btn btn-outline btn-sm" disabled={!!busy} onClick={() => onExport(fmt)}>
          {busy === fmt ? "Preparing…" : name}
        </button>
      ))}
    </div>
  );
}
