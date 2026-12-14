import api from "./api.js";

export const catalogApi = {
  categories: () => api.get("/categories/"),
  products: (params) => api.get("/products/", { params }),
  product: (id) => api.get(`/products/${id}/`),
  activeOffers: () => api.get("/offers/active/"),
};

export const reviewsApi = {
  list: (productId, params) => api.get(`/products/${productId}/reviews/`, { params }),
  mine: (productId) => api.get(`/products/${productId}/reviews/mine/`),
  save: (productId, body) => api.put(`/products/${productId}/reviews/mine/`, body),
  remove: (productId) => api.delete(`/products/${productId}/reviews/mine/`),
};

export const pincodeApi = {
  check: (pin) => api.get("/pincode/check/", { params: { pin } }),
};

export const returnsApi = {
  request: (itemId, body) => api.post(`/orders/items/${itemId}/return/`, body),
  list: (params) => api.get("/returns/", { params }),
  cancel: (id) => api.post(`/returns/${id}/cancel/`),
  payout: (id, body) => api.post(`/returns/${id}/payout/`, body),
};

export const notificationsApi = {
  list: () => api.get("/notifications/"),
  read: (body) => api.post("/notifications/read/", body),
};

/** The notification bell for every role (customer, seller, admin, delivery partner). */
export const inboxApi = {
  list: () => api.get("/inbox/"),
  read: (body) => api.post("/inbox/read/", body),
};

export const stockAlertApi = {
  get: (productId) => api.get(`/products/${productId}/notify-me/`),
  subscribe: (productId) => api.put(`/products/${productId}/notify-me/`),
  unsubscribe: (productId) => api.delete(`/products/${productId}/notify-me/`),
};

/** Download the invoice PDF for an order (needs the auth header, so it can't be a plain link). */
export async function downloadInvoice(orderId, code) {
  const { data } = await api.get(`/orders/${orderId}/invoice/`, { responseType: "blob" });
  const url = URL.createObjectURL(data);
  const a = document.createElement("a");
  a.href = url; a.download = `invoice-${code || orderId}.pdf`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** Open the seller's packing slips or shipping labels (PDF) in a new tab. kind: "packing-slips" | "labels". */
export async function openSellerDocument(kind, orderIds) {
  const tab = window.open("", "_blank"); // opened first so the browser doesn't treat it as a pop-up
  try {
    const { data } = await api.get(`/seller/documents/${kind}/`, { params: { orders: orderIds.join(",") }, responseType: "blob" });
    const url = URL.createObjectURL(data);
    if (tab) tab.location.href = url;
    else { const a = document.createElement("a"); a.href = url; a.download = `${kind}.pdf`; document.body.appendChild(a); a.click(); a.remove(); }
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    if (tab) tab.close();
    // error bodies arrive as blobs because of responseType; turn them back into a readable message
    if (e?.response?.data instanceof Blob) {
      try { e.response.data = JSON.parse(await e.response.data.text()); } catch { /* keep as is */ }
    }
    throw e;
  }
}

export const cartApi = {
  get: () => api.get("/cart/"),
  add: (product_id, quantity = 1, variant_id = null) => api.post("/cart/items/", { product_id, quantity, ...(variant_id ? { variant_id } : {}) }),
  update: (id, quantity) => api.patch(`/cart/items/${id}/`, { quantity }),
  remove: (id) => api.delete(`/cart/items/${id}/`),
};

export const wishlistApi = {
  get: () => api.get("/wishlist/"),
  add: (product_id) => api.post("/wishlist/", { product_id }),
  remove: (product_id) => api.delete(`/wishlist/${product_id}/`),
};

export const ordersApi = {
  list: () => api.get("/orders/"),
  tracking: (id) => api.get(`/orders/${id}/tracking/`),
  confirmCourier: (shipmentId) => api.post(`/orders/shipments/${shipmentId}/confirm-courier/`),
  disputeCourier: (shipmentId, reason) => api.post(`/orders/shipments/${shipmentId}/dispute-courier/`, { reason }),
  cancel: (id, body = {}) => api.post(`/orders/${id}/cancel/`, body),
  checkout: (payload) => api.post("/orders/", payload),
  applyCoupon: (code) => api.post("/coupons/apply/", { code }),
  addresses: () => api.get("/shipping-addresses/"),
  saveAddress: (payload) => api.post("/shipping-addresses/", payload),
  updateAddress: (id, payload) => api.patch(`/shipping-addresses/${id}/`, payload),
  deleteAddress: (id) => api.delete(`/shipping-addresses/${id}/`),
  createPayment: (orderId) => api.post(`/payments/razorpay/${orderId}/create/`),
  verifyPayment: (orderId, payload) => api.post(`/payments/razorpay/${orderId}/verify/`, payload),
  paymentFailed: (orderId, payload = {}) => api.post(`/payments/razorpay/${orderId}/failure/`, payload),
  createQRPayment: (orderId) => api.post(`/payments/razorpay/${orderId}/qr/`),
  qrPaymentStatus: (orderId) => api.get(`/payments/razorpay/${orderId}/qr/status/`),
};

export const sellerApi = {
  profile: () => api.get("/seller/profile/"),
  products: (params) => api.get("/seller/products/", { params }),
  createProduct: (data) => api.post("/seller/products/", data),
  updateProduct: (id, data) => api.patch(`/seller/products/${id}/`, data),
  deleteProduct: (id) => api.delete(`/seller/products/${id}/`),
  uploadImage: (file) => {
    const body = new FormData();
    body.append("image", file);
    return api.post("/seller/upload-image/", body, { timeout: 60000 });
  },
  orders: (params) => api.get("/seller/orders/", { params }),
  updateOrder: (id, status, extra = {}) => api.patch(`/seller/orders/${id}/`, { status, ...extra }),
  notifications: () => api.get("/seller/notifications/"),
  markNotificationRead: (id) => api.patch(`/seller/notifications/${id}/read/`),
  savePushSubscription: (subscription) => api.post("/seller/push-subscription/", subscription),
  deletePushSubscription: (endpoint) => api.delete("/seller/push-subscription/", { data: { endpoint } }),
  offers: () => api.get("/seller/offers/"),
  createOffer: (payload) => api.post("/seller/offers/", payload),
  updateOffer: (id, payload) => api.patch(`/seller/offers/${id}/`, payload),
  deleteOffer: (id) => api.delete(`/seller/offers/${id}/`),
  pickup: () => api.get("/seller/pickup/"),
  savePickup: (payload) => api.patch("/seller/pickup/", payload),
  shipments: () => api.get("/seller/shipments/"),
  returnReceived: (id) => api.post(`/seller/shipments/${id}/return-received/`),
  returningParcels: () => api.get("/seller/shipments/", { params: { scope: "returns" } }),
  stats: (params) => api.get("/seller/stats/", { params }),
  earnings: (params) => api.get("/seller/earnings/", { params }),
  earningItems: (params) => api.get("/seller/earnings/items/", { params }),
  payouts: (params) => api.get("/seller/payouts/", { params }),
  exportEarnings: (params) => api.get("/seller/earnings/export/", { params, responseType: "blob" }),
  importProducts: (file, mode) => { const f = new FormData(); f.append("file", file); f.append("mode", mode); return api.post("/seller/products/import/", f); },
  importTemplate: () => api.get("/seller/products/import/template/", { responseType: "blob" }),
  returns: (params) => api.get("/seller/returns/", { params }),
  returnAction: (id, action, note) => api.post(`/seller/returns/${id}/${action}/`, { note }),
  coupons: () => api.get("/seller/coupons/"),
  createCoupon: (payload) => api.post("/seller/coupons/", payload),
  updateCoupon: (id, payload) => api.patch(`/seller/coupons/${id}/`, payload),
  deleteCoupon: (id) => api.delete(`/seller/coupons/${id}/`),
};

export const deliveryApi = {
  me: () => api.get("/delivery/me/"),
  setAvailable: (is_available) => api.patch("/delivery/me/", { is_available }),
  shipments: () => api.get("/delivery/shipments/"),
  shipment: (id) => api.get(`/delivery/shipments/${id}/`),
  start: (id) => api.post(`/delivery/shipments/${id}/start/`),
  ping: (id, body) => api.post(`/delivery/shipments/${id}/ping/`, body, { timeout: 8000 }),
  deliver: (id, otp) => api.post(`/delivery/shipments/${id}/deliver/`, { otp }),
  failed: (id, body) => api.post(`/delivery/shipments/${id}/failed/`, body),
  route: (id, params) => api.get(`/delivery/shipments/${id}/route/`, { params, timeout: 12000 }),
  pickups: () => api.get("/delivery/pickups/"),
  collectPickup: (id, code) => api.post(`/delivery/pickups/${id}/collect/`, { code }),
  deliverPickup: (id) => api.post(`/delivery/pickups/${id}/deliver/`),
  failPickup: (id, body) => api.post(`/delivery/pickups/${id}/failed/`, body),
  stats: () => api.get("/delivery/stats/"),
  history: (params) => api.get("/delivery/history/", { params }),
  updateMe: (body) => api.patch("/delivery/me/", body),
  setArea: (body) => api.patch("/delivery/me/area/", body),
  apply: (body) => api.post("/delivery/apply/", body),
};
