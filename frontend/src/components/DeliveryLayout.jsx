import { Link, Outlet, useNavigate } from "react-router-dom";
import Icon from "./Icon.jsx";
import Avatar from "./Avatar.jsx";
import Logo from "./Logo.jsx";
import NotificationBell from "./NotificationBell.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import "../styles/delivery.css";

/** Deliberately minimal and mobile-first: the partner uses this one-handed on a bike. */
export default function DeliveryLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <div className="dp">
      <header className="dp-top">
        <Logo />
        <div className="dp-row" style={{ gap: ".5rem", flexWrap: "nowrap" }}>
          <NotificationBell />
          <Link to="/delivery/activity" className="icon-btn" aria-label="Activity history"><Icon name="list" size={18} /></Link>
          <Link to="/delivery/account" aria-label="My account"><Avatar user={user} size="sm" /></Link>
          <button className="icon-btn" aria-label="Sign out" onClick={async () => { await logout(); navigate("/login"); }}><Icon name="logout" size={18} /></button>
        </div>
      </header>
      <main className="dp-main"><Outlet /></main>
    </div>
  );
}
