import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import Historical from "./pages/Historical";
import FutureEarnings from "./pages/FutureEarnings";
import Companies from "./pages/Companies";
import CompanyProfile from "./pages/CompanyProfile";
import Analyzer from "./pages/Analyzer";
import Results from "./pages/Results";
import SentimentTrends from "./pages/SentimentTrends";
import Drift from "./pages/Drift";
import EventStudy from "./pages/EventStudy";
import Backtesting from "./pages/Backtesting";
import Predictor from "./pages/Predictor";
import ModelPerformance from "./pages/ModelPerformance";
import Watchlist from "./pages/Watchlist";
import Notifications from "./pages/Notifications";
import Settings from "./pages/Settings";
import NotFound from "./pages/NotFound";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="future" element={<FutureEarnings />} />
        <Route path="historical" element={<Historical />} />
        <Route path="companies" element={<Companies />} />
        <Route path="companies/:ticker" element={<CompanyProfile />} />
        <Route path="analyzer" element={<Analyzer />} />
        <Route path="results/:id" element={<Results />} />
        <Route path="sentiment" element={<SentimentTrends />} />
        <Route path="drift" element={<Drift />} />
        <Route path="event-study" element={<EventStudy />} />
        <Route path="backtesting" element={<Backtesting />} />
        <Route path="predictor" element={<Predictor />} />
        <Route path="models" element={<ModelPerformance />} />
        <Route path="watchlist" element={<Watchlist />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="settings" element={<Settings />} />
        <Route path="dashboard" element={<Navigate to="/" replace />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
