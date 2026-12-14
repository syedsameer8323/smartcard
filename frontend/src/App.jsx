import { Navigate, Route, Routes } from "react-router-dom";
import Landing from "./pages/Landing.jsx";
import Login from "./pages/Login.jsx";
import Register from "./pages/Register.jsx";
import ForgotPassword from "./pages/ForgotPassword.jsx";
import ResetPassword from "./pages/ResetPassword.jsx";
import VerifyEmail from "./pages/VerifyEmail.jsx";
import VerifyOTP from "./pages/VerifyOTP.jsx";
import { ProtectedRoute, GuestRoute } from "./routes/ProtectedRoute.jsx";
import CustomerLayout from "./components/CustomerLayout.jsx";
import SellerLayout from "./components/SellerLayout.jsx";
import AdminLayout from "./components/AdminLayout.jsx";
import AdminDashboard from "./pages/admin/Dashboard.jsx";
import AdminUsers from "./pages/admin/Users.jsx";
import AdminSellers from "./pages/admin/Sellers.jsx";
import AdminAuditLog from "./pages/admin/AuditLog.jsx";
import AdminProducts from "./pages/admin/Products.jsx";
import AdminCategories from "./pages/admin/Categories.jsx";
import AdminOrders from "./pages/admin/Orders.jsx";
import AdminOrderDetail from "./pages/admin/OrderDetail.jsx";
import AdminPayments from "./pages/admin/Payments.jsx";
import AdminFinance from "./pages/admin/Finance.jsx";
import AdminPromotions from "./pages/admin/Promotions.jsx";
import AdminReports from "./pages/admin/Reports.jsx";
import AdminSettings from "./pages/admin/Settings.jsx";
import AdminSupport from "./pages/admin/Support.jsx";
import AdminSupportTicket from "./pages/admin/SupportTicket.jsx";
import AdminStaff from "./pages/admin/Staff.jsx";
import AdminDelivery from "./pages/admin/Delivery.jsx";
import AdminReviews from "./pages/admin/Reviews.jsx";
import AdminServiceAreas from "./pages/admin/ServiceAreas.jsx";
import DeliveryLayout from "./components/DeliveryLayout.jsx";
import DeliveryDashboard from "./pages/delivery/Dashboard.jsx";
import ShipmentRun from "./pages/delivery/ShipmentRun.jsx";
import RiderHistory from "./pages/delivery/History.jsx";
import RiderEarnings from "./pages/delivery/Earnings.jsx";
import RiderProfile from "./pages/delivery/Me.jsx";
import RiderHelp from "./pages/delivery/Help.jsx";
import DeliveryLogin from "./pages/delivery/DeliveryLogin.jsx";
import DeliveryApply from "./pages/delivery/DeliveryApply.jsx";
import TrackOrder from "./pages/customer/TrackOrder.jsx";
import SellerDeliveries from "./pages/seller/Deliveries.jsx";
import SupportPage from "./pages/SupportPage.jsx";
import Home from "./pages/customer/Home.jsx";
import Shop from "./pages/customer/Shop.jsx";
import ProductDetail from "./pages/customer/ProductDetail.jsx";
import Cart from "./pages/customer/Cart.jsx";
import Checkout from "./pages/customer/Checkout.jsx";
import Wishlist from "./pages/customer/Wishlist.jsx";
import Orders from "./pages/customer/Orders.jsx";
import Profile from "./pages/customer/Profile.jsx";
import Activity from "./pages/Activity.jsx";
import AdminAnalytics from "./pages/admin/Analytics.jsx";
import Returns from "./pages/customer/Returns.jsx";
import SellerReturns from "./pages/seller/Returns.jsx";
import SellerEarnings from "./pages/seller/Earnings.jsx";
import AdminReturns from "./pages/admin/Returns.jsx";
import AdminReturnPickups from "./pages/admin/ReturnPickups.jsx";
import Overview from "./pages/seller/Overview.jsx";
import SellerProducts from "./pages/seller/Products.jsx";
import SellerOrders from "./pages/seller/Orders.jsx";
import SellerCoupons from "./pages/seller/Coupons.jsx";
import SellerOffers from "./pages/seller/Offers.jsx";
import AIShoppingAssistant from "./components/AIShoppingAssistant.jsx";

export default function App() {
  return (
    <>
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route element={<GuestRoute />}>
        <Route path="/login" element={<Login />} />
        <Route path="/delivery/login" element={<DeliveryLogin />} />
        <Route path="/delivery/apply" element={<DeliveryApply />} />
        <Route path="/verify-otp" element={<VerifyOTP />} />
        <Route path="/verify-email" element={<VerifyEmail />} />
        <Route path="/register" element={<Register />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
      </Route>

      <Route element={<ProtectedRoute roles={["customer"]} />}>
        <Route element={<CustomerLayout />}>
          <Route path="/dashboard" element={<Home />} />
          <Route path="/shop" element={<Shop />} />
          <Route path="/product/:id" element={<ProductDetail />} />
          <Route path="/cart" element={<Cart />} />
          <Route path="/checkout" element={<Checkout />} />
          <Route path="/wishlist" element={<Wishlist />} />
          <Route path="/orders" element={<Orders />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/activity" element={<Activity />} />
          <Route path="/returns" element={<Returns />} />
          <Route path="/orders/:id/track" element={<TrackOrder />} />
          <Route path="/support" element={<SupportPage />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute roles={["seller"]} />}>
        <Route element={<SellerLayout />}>
          <Route path="/seller" element={<Overview />} />
          <Route path="/seller/products" element={<SellerProducts />} />
          <Route path="/seller/orders" element={<SellerOrders />} />
          <Route path="/seller/deliveries" element={<SellerDeliveries />} />
          <Route path="/seller/returns" element={<SellerReturns />} />
          <Route path="/seller/earnings" element={<SellerEarnings />} />
          <Route path="/seller/offers" element={<SellerOffers />} />
          <Route path="/seller/coupons" element={<SellerCoupons />} />
          <Route path="/seller/support" element={<SupportPage />} />
          <Route path="/seller/activity" element={<Activity />} />
          <Route path="/seller/account" element={<Profile />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute roles={["admin"]} />}>
        <Route element={<AdminLayout />}>
          <Route path="/admin" element={<AdminDashboard />} />
          <Route path="/admin/sellers" element={<AdminSellers />} />
          <Route path="/admin/users" element={<AdminUsers />} />
          <Route path="/admin/audit" element={<AdminAuditLog />} />
          <Route path="/admin/products" element={<AdminProducts />} />
          <Route path="/admin/categories" element={<AdminCategories />} />
          <Route path="/admin/orders" element={<AdminOrders />} />
          <Route path="/admin/orders/:id" element={<AdminOrderDetail />} />
          <Route path="/admin/payments" element={<AdminPayments />} />
          <Route path="/admin/finance" element={<AdminFinance />} />
          <Route path="/admin/promotions" element={<AdminPromotions />} />
          <Route path="/admin/reports" element={<AdminReports />} />
          <Route path="/admin/settings" element={<AdminSettings />} />
          <Route path="/admin/support" element={<AdminSupport />} />
          <Route path="/admin/support/:id" element={<AdminSupportTicket />} />
          <Route path="/admin/staff" element={<AdminStaff />} />
          <Route path="/admin/delivery" element={<AdminDelivery />} />
          <Route path="/admin/returns" element={<AdminReturns />} />
          <Route path="/admin/return-pickups" element={<AdminReturnPickups />} />
          <Route path="/admin/reviews" element={<AdminReviews />} />
          <Route path="/admin/service-areas" element={<AdminServiceAreas />} />
          <Route path="/admin/analytics" element={<AdminAnalytics />} />
          <Route path="/admin/activity" element={<Activity />} />
          <Route path="/admin/account" element={<Profile />} />
        </Route>
      </Route>

      <Route element={<ProtectedRoute roles={["delivery"]} />}>
        <Route element={<DeliveryLayout />}>
          <Route path="/delivery" element={<DeliveryDashboard />} />
          <Route path="/delivery/shipments/:id" element={<ShipmentRun />} />
          <Route path="/delivery/activity" element={<Activity />} />
          <Route path="/delivery/history" element={<RiderHistory />} />
          <Route path="/delivery/earnings" element={<RiderEarnings />} />
          <Route path="/delivery/help" element={<RiderHelp />} />
          <Route path="/delivery/account" element={<RiderProfile />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    <AIShoppingAssistant />
    </>
  );
}
