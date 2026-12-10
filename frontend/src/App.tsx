import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { CatalogPage } from "./pages/CatalogPage";
import { NoticesPage } from "./pages/NoticesPage";
import { PaymentReturnPage } from "./pages/PaymentReturnPage";
import { TicketPage } from "./pages/TicketPage";
import { TicketsPage } from "./pages/TicketsPage";
import { TripPage } from "./pages/TripPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { ActivityPage } from "./pages/admin/ActivityPage";
import { AdminLayout } from "./pages/admin/AdminLayout";
import { BookingsPage } from "./pages/admin/BookingsPage";
import { CitiesPage } from "./pages/admin/CitiesPage";
import { OverviewPage } from "./pages/admin/OverviewPage";
import { ScheduleFormPage } from "./pages/admin/ScheduleFormPage";
import { ScheduleListPage } from "./pages/admin/ScheduleListPage";

function Gate({ admin = false, children }: { admin?: boolean; children: ReactNode }) {
  const { user, ready } = useAuth();
  if (!ready) return <div className="center-screen">Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  if (admin && user.role !== "admin") return <Navigate to="/app" replace />;
  if (!admin && user.role === "admin") return <Navigate to="/admin" replace />;
  return children;
}

function HomeRedirect() {
  const { user, ready } = useAuth();
  if (!ready) return <div className="center-screen">Loading…</div>;
  if (!user) return <Navigate to="/login" replace />;
  return <Navigate to={user.role === "admin" ? "/admin" : "/app"} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/app" element={<Gate><CatalogPage /></Gate>} />
      <Route path="/app/trips/:id" element={<Gate><TripPage /></Gate>} />
      <Route path="/app/payments/return" element={<Gate><PaymentReturnPage /></Gate>} />
      <Route path="/app/tickets" element={<Gate><TicketsPage /></Gate>} />
      <Route path="/app/tickets/:code" element={<Gate><TicketPage /></Gate>} />
      <Route path="/app/notices" element={<Gate><NoticesPage /></Gate>} />
      <Route path="/admin" element={<Gate admin><AdminLayout /></Gate>}>
        <Route index element={<OverviewPage />} />
        <Route path="flights" element={<ScheduleListPage kind="flight" />} />
        <Route path="flights/new" element={<ScheduleFormPage kind="flight" />} />
        <Route path="flights/:id" element={<ScheduleFormPage kind="flight" />} />
        <Route path="buses" element={<ScheduleListPage kind="bus" />} />
        <Route path="buses/new" element={<ScheduleFormPage kind="bus" />} />
        <Route path="buses/:id" element={<ScheduleFormPage kind="bus" />} />
        <Route path="bookings" element={<BookingsPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="cities" element={<CitiesPage />} />
      </Route>
      <Route path="*" element={<HomeRedirect />} />
    </Routes>
  );
}
