import { Outlet, useNavigate } from "react-router-dom";
import Icon from "./Icon.jsx";
import Logo from "./Logo.jsx";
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
          <small className="muted">{user?.name}</small>
          <button className="icon-btn" aria-label="Sign out" onClick={async () => { await logout(); navigate("/login"); }}><Icon name="logout" size={18} /></button>
        </div>
      </header>
      <main className="dp-main"><Outlet /></main>
    </div>
  );
}
