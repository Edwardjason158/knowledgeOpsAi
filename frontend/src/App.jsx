import { Route, Routes } from "react-router-dom";
import AppLayout from "./layouts/AppLayout";
import Overview from "./pages/Overview";
import Assistant from "./pages/Assistant";
import GitHubPage from "./pages/GitHubPage";
import GmailPage from "./pages/GmailPage";
import KnowledgeBase from "./pages/KnowledgeBase";
import AgentActivity from "./pages/AgentActivity";
import Evidence from "./pages/Evidence";
import Settings from "./pages/Settings";

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<Overview />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="github" element={<GitHubPage />} />
        <Route path="gmail" element={<GmailPage />} />
        <Route path="knowledge" element={<KnowledgeBase />} />
        <Route path="agents" element={<AgentActivity />} />
        <Route path="evidence" element={<Evidence />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<p className="p-6 text-sm text-slate-600">Page not found.</p>} />
      </Route>
    </Routes>
  );
}
