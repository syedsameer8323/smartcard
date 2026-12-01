import "../styles/phase3b.css";

/** Size / colour chips. Sold-out options stay visible but can't be picked. */
export default function VariantPicker({ variants, value, onChange }) {
  if (!variants?.length) return null;
  return (
    <div className="variant-picker" role="radiogroup" aria-label="Choose an option">
      <span className="variant-title">Option{value ? <b>: {variants.find((v) => v.id === value)?.label}</b> : null}</span>
      <div className="variant-chips">
        {variants.map((v) => (
          <button key={v.id} type="button" role="radio" aria-checked={value === v.id} disabled={!v.in_stock}
            className={`vchip ${value === v.id ? "on" : ""}`} onClick={() => onChange(v.id)} title={v.in_stock ? "" : "Sold out"}>
            {v.label}{v.in_stock && v.stock <= 3 && <small>{v.stock} left</small>}
          </button>
        ))}
      </div>
    </div>
  );
}
