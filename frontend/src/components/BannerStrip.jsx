import { Link } from "react-router-dom";
import api from "../services/api.js";
import { useAsync } from "../utils/hooks.js";
import "../styles/banners.css";

function BannerLink({ to, children }) {
  if (!to) return <div className="banner-card">{children}</div>;
  if (to.startsWith("/")) return <Link to={to} className="banner-card">{children}</Link>;
  return <a href={to} className="banner-card" rel="noopener noreferrer">{children}</a>;
}

/** Promotional banners managed by admins. Renders nothing when there are none. */
export default function BannerStrip() {
  const { data } = useAsync(() => api.get("/banners/"), []);
  const banners = Array.isArray(data) ? data : [];
  if (banners.length === 0) return null;
  return (
    <section className="banner-strip" aria-label="Promotions">
      {banners.map((b) => (
        <BannerLink key={b.id} to={b.link_url}>
          <img src={b.image_url} alt="" loading="lazy" />
          <span className="banner-text"><b>{b.title}</b>{b.subtitle && <small>{b.subtitle}</small>}</span>
        </BannerLink>
      ))}
    </section>
  );
}
