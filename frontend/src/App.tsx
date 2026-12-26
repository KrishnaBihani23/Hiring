import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { useAuth } from "./lib/AuthContext";
import { Applications } from "./pages/Applications";
import { Chat } from "./pages/Chat";
import { Companies } from "./pages/Companies";
import { Dashboard } from "./pages/Dashboard";
import { Documents } from "./pages/Documents";
import { Jobs } from "./pages/Jobs";
import { Matches } from "./pages/Matches";
import { Login } from "./pages/Login";
import { Profile } from "./pages/Profile";

export function App() {
  const { session, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading...
      </div>
    );
  }

  if (!session) {
    return <Login />;
  }

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="matches" element={<Matches />} />
        <Route path="companies" element={<Companies />} />
        <Route path="profile" element={<Profile />} />
        <Route path="documents" element={<Documents />} />
        <Route path="applications" element={<Applications />} />
        <Route path="chat" element={<Chat />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
