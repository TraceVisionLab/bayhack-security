import { Navigate, Route, Routes } from "react-router";
import AssistantPage from "./pages/AssistantPage";
import DeviceDetailPage from "./pages/DeviceDetailPage";
import EventDetailPage from "./pages/EventDetailPage";
import EventsPage from "./pages/EventsPage";
import HomePage from "./pages/HomePage";
import MessagesPage from "./pages/MessagesPage";
import ProfilePage from "./pages/ProfilePage";
import TwinEmbedPage from "./pages/TwinEmbedPage";
import { ScrollToTop } from "./components/ui";
import LoginPage from "./pages/LoginPage";
import RegisterPage from "./pages/RegisterPage";

export default function App() {
  return (
    <>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/devices/:cameraId" element={<DeviceDetailPage />} />
        <Route path="/events" element={<EventsPage />} />
        <Route path="/events/:eventId" element={<EventDetailPage />} />
        <Route path="/trace" element={<AssistantPage />} />
        {/* The station twin from <repo>/3D_generation. pages/TwinPage.tsx is the earlier hand-built scene, no longer routed. */}
        <Route path="/twin" element={<TwinEmbedPage />} />
        <Route path="/messages" element={<MessagesPage />} />
        <Route path="/profile" element={<ProfilePage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <ScrollToTop />
    </>
  );
}
