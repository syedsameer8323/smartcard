import { useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import AreaCard from "../../components/AreaCard.jsx";
import Avatar from "../../components/Avatar.jsx";
import DeleteAccountPanel from "../../components/DeleteAccountPanel.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import Spinner from "../../components/Spinner.jsx";
import { useToast } from "../../components/Toast.jsx";
import { useAuth } from "../../context/AuthContext.jsx";
import { authApi, parseApiError } from "../../services/api.js";
import { deliveryApi } from "../../services/shop.js";
import { compressImage } from "../../utils/image.js";

const VEHICLES = [["bike", "Motorbike"], ["scooter", "Scooter"], ["bicycle", "Bicycle"], ["van", "Van"]];

export default function RiderProfile() {
  const { me, reloadMe, signOut } = useOutletContext();
  const { user, getCurrentUser } = useAuth();
  const toast = useToast();
  const fileRef = useRef(null);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [name, setName] = useState(me.name);
  const [det, setDet] = useState({ phone: me.phone, vehicle_type: me.vehicle_type, vehicle_number: me.vehicle_number || "" });
  const [pw, setPw] = useState({ current: "", next: "" });
  const [busy, setBusy] = useState("");
  const run = async (key, fn, ok) => {
    setBusy(key);
    try { await fn(); toast.success(ok); } catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(""); }
  };

  const choosePhoto = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) return toast.error("Please choose a JPG, PNG or WebP photo.");
    setPhotoBusy(true);
    try { await authApi.uploadAvatar(await compressImage(file)); await getCurrentUser(); toast.success("Photo updated"); }
    catch (err) { toast.error(parseApiError(err).message); } finally { setPhotoBusy(false); }
  };

  return (
    <>
      <h1>Profile</h1>
      <div className="rd-card" style={{ justifyItems: "center", textAlign: "center" }}>
        <Avatar user={user} size="xl" />
        <div><b>{me.name}</b><br /><small className="muted">{me.email}</small></div>
        <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" onChange={choosePhoto} aria-label="Choose a profile photo" style={{ position: "absolute", width: 1, height: 1, opacity: 0 }} />
        <div className="rd-row" style={{ justifyContent: "center" }}>
          <button className="rd-btn soft sm" disabled={photoBusy} onClick={() => fileRef.current?.click()}>{photoBusy ? <Spinner /> : user?.avatar_url ? "Change photo" : "Add photo"}</button>
          {user?.avatar_url && <button className="rd-btn line sm" disabled={photoBusy} onClick={() => run("rm", async () => { await authApi.removeAvatar(); await getCurrentUser(); }, "Photo removed")}>Remove</button>}
        </div>
      </div>

      <form className="rd-card" onSubmit={(e) => { e.preventDefault(); run("name", async () => { await authApi.updateProfile(name.trim()); await getCurrentUser(); reloadMe(); }, "Name updated"); }}>
        <label className="rd-label">Full name<input className="rd-input" value={name} onChange={(e) => setName(e.target.value)} maxLength={150} /></label>
        <button className="rd-btn soft" disabled={busy === "name" || name.trim().length < 2 || name.trim() === me.name}>Save name</button>
      </form>

      <form className="rd-card" onSubmit={(e) => { e.preventDefault(); run("det", async () => { await deliveryApi.updateMe(det); reloadMe(); }, "Details updated"); }}>
        <h3>Phone &amp; vehicle</h3>
        <label className="rd-label">Phone<input className="rd-input" inputMode="tel" value={det.phone} onChange={(e) => setDet({ ...det, phone: e.target.value })} /></label>
        <label className="rd-label">Vehicle<select className="rd-input" value={det.vehicle_type} onChange={(e) => setDet({ ...det, vehicle_type: e.target.value })}>{VEHICLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="rd-label">Vehicle number<input className="rd-input" maxLength={20} value={det.vehicle_number} onChange={(e) => setDet({ ...det, vehicle_number: e.target.value })} /></label>
        <button className="rd-btn soft" disabled={busy === "det"}>Save details</button>
      </form>

      <AreaCard me={me} onSaved={reloadMe} />

      <form className="rd-card" onSubmit={(e) => { e.preventDefault(); run("pw", async () => { await authApi.changePassword({ current_password: pw.current, new_password: pw.next }); setPw({ current: "", next: "" }); }, "Password changed. Remembered phones were signed out."); }}>
        <h3>Change password</h3>
        <PasswordInput id="rp-cur" label="Current password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} autoComplete="current-password" />
        <PasswordInput id="rp-new" label="New password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} autoComplete="new-password" />
        <button className="rd-btn soft" disabled={busy === "pw" || !pw.current || !pw.next}>Update password</button>
      </form>

      <div className="rd-card"><Link className="rd-btn soft block" to="/delivery/help">🆘 Help &amp; support</Link><Link className="rd-btn line block" to="/delivery/activity">Activity history</Link></div>
      <button className="rd-btn line block" onClick={signOut}>Sign out</button>
      <DeleteAccountPanel />
    </>
  );
}
