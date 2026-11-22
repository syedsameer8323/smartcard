import { useEffect, useState } from "react";
import api from "../services/api.js";

const DEFAULTS = { shipping_fee: "0", free_shipping_above: "0", gst_percent: "0" };
let cached = null;

/** Shipping charge for an amount (after discounts), using the admin's store settings. */
export function shippingFor(settings, amount) {
  const fee = Number(settings.shipping_fee) || 0;
  const threshold = Number(settings.free_shipping_above) || 0;
  if (fee <= 0) return 0;
  if (threshold > 0 && amount >= threshold) return 0;
  return fee;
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
