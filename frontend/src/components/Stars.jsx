import { useState } from "react";
import "../styles/phase3.css";

const STAR = "M12 2l3 6.9 7.4.6-5.6 4.8 1.7 7.2L12 17.8 5.5 21.5l1.7-7.2L1.6 9.5 9 8.9 12 2z";

function Star({ fill, size }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className="star">
      <path d={STAR} className="star-bg" />
      <clipPath id={`c${fill}${size}`}><rect x="0" y="0" width={24 * fill} height="24" /></clipPath>
      <path d={STAR} className="star-fg" clipPath={`url(#c${fill}${size})`} />
    </svg>
  );
}

/** Read-only stars. `value` can be fractional (4.3 shows a partly filled fifth star). */
export function Stars({ value = 0, size = 16 }) {
  const v = Number(value) || 0;
  return (
    <span className="stars" role="img" aria-label={`${v.toFixed(1)} out of 5 stars`}>
      {[0, 1, 2, 3, 4].map((i) => <Star key={i} size={size} fill={Math.max(0, Math.min(1, v - i))} />)}
    </span>
  );
}

/** Compact "★ 4.3 (12)" used on product cards. Renders nothing until a product has reviews. */
export function RatingBadge({ product }) {
  if (!product?.rating_count) return null;
  return (
    <span className="rating-badge" title={`${Number(product.rating_avg).toFixed(1)} out of 5 from ${product.rating_count} review(s)`}>
      <svg width="13" height="13" viewBox="0 0 24 24" aria-hidden="true"><path d={STAR} fill="currentColor" /></svg>
      {Number(product.rating_avg).toFixed(1)}<small>({product.rating_count})</small>
    </span>
  );
}

/** Clickable 1–5 star picker (keyboard friendly: it is a radio group). */
export function StarInput({ value, onChange }) {
  const [hover, setHover] = useState(0);
  const shown = hover || value || 0;
  return (
    <div className="star-input" role="radiogroup" aria-label="Your rating" onMouseLeave={() => setHover(0)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={`${n} star${n > 1 ? "s" : ""}`}
          className={n <= shown ? "on" : ""} onMouseEnter={() => setHover(n)} onFocus={() => setHover(n)} onBlur={() => setHover(0)} onClick={() => onChange(n)}>
          <svg width="30" height="30" viewBox="0 0 24 24" aria-hidden="true"><path d={STAR} /></svg>
        </button>
      ))}
    </div>
  );
}
