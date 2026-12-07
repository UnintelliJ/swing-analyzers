import { Link, NavLink, Route, Routes } from "react-router-dom";
import ComparePage from "./pages/ComparePage";
import DrillsPage from "./pages/DrillsPage";
import ProgressPage from "./pages/ProgressPage";
import ProfilesPage from "./pages/ProfilesPage";
import ProfilePage from "./pages/ProfilePage";
import SessionPage from "./pages/SessionPage";
import SwingPage from "./pages/SwingPage";

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <Link to="/" className="brand">
          <span className="brand-mark" aria-hidden="true" />
          Swing Analyzers
        </Link>
        <nav className="topnav">
          <NavLink to="/" end>Golfers</NavLink>
          <NavLink to="/drills">Drill library</NavLink>
        </nav>
        <span className="topbar-note">Local only · nothing leaves this computer</span>
      </header>
      <main className="page">
        <Routes>
          <Route path="/" element={<ProfilesPage />} />
          <Route path="/profiles/:profileId" element={<ProfilePage />} />
          <Route path="/sessions/:sessionId" element={<SessionPage />} />
          <Route path="/swings/:swingId" element={<SwingPage />} />
          <Route path="/drills" element={<DrillsPage />} />
          <Route path="/profiles/:profileId/progress" element={<ProgressPage />} />
          <Route path="/compare/:a/:b" element={<ComparePage />} />
          <Route path="*" element={<p className="empty">Page not found. <Link to="/">Go home</Link></p>} />
        </Routes>
      </main>
    </div>
  );
}
