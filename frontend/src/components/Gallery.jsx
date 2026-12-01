import { useEffect, useState } from "react";
import ProductImage from "./ProductImage.jsx";
import "../styles/phase3.css";

/** Big image plus thumbnails. Falls back to the product's placeholder when it has no photos. */
export default function Gallery({ product }) {
  const images = product.images?.length ? product.images : product.image_url ? [product.image_url] : [];
  const [active, setActive] = useState(0);
  useEffect(() => setActive(0), [product.id]);
  const current = images[Math.min(active, Math.max(images.length - 1, 0))] || "";
  return (
    <div className="gallery">
      <div className="gallery-main"><ProductImage key={current} product={{ ...product, image_url: current }} /></div>
      {images.length > 1 && (
        <div className="gallery-thumbs" role="tablist" aria-label="Product photos">
          {images.map((url, i) => (
            <button key={url} type="button" role="tab" aria-selected={i === active} aria-label={`Photo ${i + 1} of ${images.length}`}
              className={i === active ? "on" : ""} onClick={() => setActive(i)}>
              <img src={url} alt="" loading="lazy" />
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
