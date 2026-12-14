import api, { parseApiError } from "./api.js";

/** First field error if the server sent any, otherwise the general message. */
export function errorText(error) {
  const err = parseApiError(error);
  return Object.values(err.fieldErrors || {})[0] || err.message;
}

export const adminApi = {
  me: () => api.get("/admin/me/"),
  dashboard: () => api.get("/admin/dashboard/"),
  analytics: (params) => api.get("/admin/analytics/", { params }),
  users: (params) => api.get("/admin/users/", { params }),
  setUserActive: (id, body) => api.post(`/admin/users/${id}/status/`, body),
  sellers: (params) => api.get("/admin/sellers/", { params }),
  updateSeller: (id, body) => api.patch(`/admin/sellers/${id}/`, body),
  auditLog: (params) => api.get("/admin/audit-log/", { params }),
  // catalog
  products: (params) => api.get("/admin/products/", { params }),
  moderateProduct: (id, body) => api.post(`/admin/products/${id}/moderate/`, body),
  bulkModerate: (body) => api.post("/admin/products/bulk/", body),
  deleteProduct: (id) => api.delete(`/admin/products/${id}/`),
  categories: () => api.get("/admin/categories/"),
  createCategory: (body) => api.post("/admin/categories/", body),
  updateCategory: (id, body) => api.patch(`/admin/categories/${id}/`, body),
  deleteCategory: (id) => api.delete(`/admin/categories/${id}/`),
  returns: (params) => api.get("/admin/returns/", { params }),
  returnAction: (id, action, note) => api.post(`/admin/returns/${id}/${action}/`, { note }),
  // reviews and delivery areas
  reviews: (params) => api.get("/admin/reviews/", { params }),
  moderateReview: (id, body) => api.post(`/admin/reviews/${id}/moderate/`, body),
  deleteReview: (id) => api.delete(`/admin/reviews/${id}/`),
  serviceAreas: (params) => api.get("/admin/service-areas/", { params }),
  addServiceAreas: (body) => api.post("/admin/service-areas/add/", body),
  updateServiceArea: (id, body) => api.patch(`/admin/service-areas/${id}/`, body),
  deleteServiceArea: (id) => api.delete(`/admin/service-areas/${id}/`),
  // orders and payments
  orders: (params) => api.get("/admin/orders/", { params }),
  order: (id) => api.get(`/admin/orders/${id}/`),
  cancelOrder: (id, body) => api.post(`/admin/orders/${id}/cancel/`, body),
  setItemStatus: (id, itemId, body) => api.post(`/admin/orders/${id}/items/${itemId}/status/`, body),
  payments: (params) => api.get("/admin/payments/", { params }),
  paymentsHealth: () => api.get("/admin/payments/health/"),
  approveRefund: (id) => api.post(`/admin/payments/refunds/${id}/approve/`),
  retryRefund: (id) => api.post(`/admin/payments/refunds/${id}/retry/`),
  markRefundDone: (id, reference) => api.post(`/admin/payments/refunds/${id}/mark-done/`, { reference }),
  // delivery
  deliveryPartners: () => api.get("/admin/delivery/partners/"),
  createPartner: (body) => api.post("/admin/delivery/partners/", body),
  updatePartner: (id, body) => api.patch(`/admin/delivery/partners/${id}/`, body),
  deliveryShipments: (params) => api.get("/admin/delivery/shipments/", { params }),
  assignShipment: (id, partner_id) => api.post(`/admin/delivery/shipments/${id}/assign/`, { partner_id }),
  resetShipmentOtp: (id) => api.post(`/admin/delivery/shipments/${id}/reset-otp/`),
  courierDelivered: (id) => api.post(`/admin/delivery/shipments/${id}/courier-delivered/`),
  resolveCourier: (id, body) => api.post(`/admin/delivery/shipments/${id}/resolve-courier/`, body),
  payPartner: (id, body) => api.post(`/admin/delivery/partners/${id}/payouts/`, body),
  deliveryLive: () => api.get("/admin/delivery/live/"),
  retryDelivery: (id, body) => api.post(`/admin/delivery/shipments/${id}/retry/`, body || {}),
  returnToSeller: (id, body) => api.post(`/admin/delivery/shipments/${id}/return/`, body || {}),
  returnReceived: (id) => api.post(`/admin/delivery/shipments/${id}/return-received/`),
  autoAssignShipment: (id) => api.post(`/admin/delivery/shipments/${id}/auto-assign/`),
  bookCourier: (id, body) => api.post(`/admin/delivery/shipments/${id}/courier/`, body),
  claimCourierDelivered: (id, body) => api.post(`/admin/delivery/shipments/${id}/courier-claim/`, body),
  payCourier: (id, body) => api.post(`/admin/delivery/shipments/${id}/courier-payment/`, body),
  receiveCod: (id, body) => api.post(`/admin/delivery/shipments/${id}/cod-received/`, body),
  uploadDeliveryProof: (file) => {
    const body = new FormData();
    body.append("image", file);
    return api.post("/admin/delivery/upload-proof/", body, { timeout: 60000 });
  },
  pickups: (params) => api.get("/admin/delivery/pickups/", { params }),
  pickupAction: (id, action, body) => api.post(`/admin/delivery/pickups/${id}/${action}/`, body || {}),
  deliveryEconomics: (params) => api.get("/admin/delivery/economics/", { params }),
  // finance and reports
  finance: (params) => api.get("/admin/finance/", { params }),
  payouts: (params) => api.get("/admin/finance/payouts/", { params }),
  recordPayout: (body) => api.post("/admin/finance/payouts/", body),
  report: (name, params) => api.get(`/admin/reports/${name}/`, { params, responseType: "blob" }),
  // promotions and settings
  coupons: (params) => api.get("/admin/coupons/", { params }),
  createCoupon: (body) => api.post("/admin/coupons/", body),
  updateCoupon: (id, body) => api.patch(`/admin/coupons/${id}/`, body),
  deleteCoupon: (id) => api.delete(`/admin/coupons/${id}/`),
  banners: () => api.get("/admin/banners/"),
  createBanner: (body) => api.post("/admin/banners/", body),
  updateBanner: (id, body) => api.patch(`/admin/banners/${id}/`, body),
  deleteBanner: (id) => api.delete(`/admin/banners/${id}/`),
  settings: () => api.get("/admin/settings/"),
  saveSettings: (body) => api.put("/admin/settings/", body),
  // support
  tickets: (params) => api.get("/admin/tickets/", { params }),
  ticket: (id) => api.get(`/admin/tickets/${id}/`),
  replyTicket: (id, body) => api.post(`/admin/tickets/${id}/reply/`, body),
  // staff
  staff: () => api.get("/admin/staff/"),
  createStaff: (body) => api.post("/admin/staff/", body),
  updateStaff: (id, body) => api.patch(`/admin/staff/${id}/`, body),
};

export const supportApi = {
  list: () => api.get("/support/tickets/"),
  create: (body) => api.post("/support/tickets/", body),
  get: (id) => api.get(`/support/tickets/${id}/`),
  reply: (id, body) => api.post(`/support/tickets/${id}/messages/`, body),
};

/** Save a blob response (CSV) as a file download. */
export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
