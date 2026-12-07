import { useEffect, useState } from "react";
import api from "../services/api.js";

const DEFAULTS = { shipping_fee: "0", free_shipping_above: "0", gst_percent: "0" };
let cached = null;

/** SmartCart promises free shipping: customers are never charged for delivery, whatever the amount. */
// eslint-disable-next-line no-unused-vars
export function shippingFor(_settings, _amount) {
  return 0;
}

/** GST that is already inside a GST-inclusive amount. */
export function gstIncluded(settings, amount) {
  const rate = Number(settings.gst_percent) || 0;
  return rate > 0 ? (amount * rate) / (100 + rate) : 0;
}

export function useStoreSettings() {
  const [settings, setSettings] = useState(cached || DEFAULTS);
  useEffect(() => {
    if (cached) return;
    api.get("/store-settings/").then(({ data }) => { cached = data; setSettings(data); }).catch(() => {});
  }, []);
  return settings;
}
