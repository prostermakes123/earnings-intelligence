import { lazy } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
const Overview = lazy(() => import("./pages/Overview"));
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Historical = lazy(() => import("./pages/Historical"));
const FutureEarnings = lazy(() => import("./pages/FutureEarnings"));
const EarningsCompare = lazy(() => import("./pages/EarningsCompare"));
const MarketOverview = lazy(() => import("./pages/MarketOverview"));
const Screener = lazy(() => import("./pages/Screener"));
const Watchlists = lazy(() => import("./pages/Watchlists"));
const FinancialNews = lazy(() => import("./pages/FinancialNews"));
const Macro = lazy(() => import("./pages/Macro"));
const Valuation = lazy(() => import("./pages/Valuation"));
const Assistant = lazy(() => import("./pages/Assistant"));
const SecFilings = lazy(() => import("./pages/SecFilings"));
const QuantLab = lazy(() => import("./pages/QuantLab"));
const Alerts = lazy(() => import("./pages/Alerts"));
const Briefings = lazy(() => import("./pages/Briefings"));
const PaperTrading = lazy(() => import("./pages/PaperTrading"));
const Companies = lazy(() => import("./pages/Companies"));
const CompanyProfile = lazy(() => import("./pages/CompanyProfile"));
const Analyzer = lazy(() => import("./pages/Analyzer"));
const Results = lazy(() => import("./pages/Results"));
const SentimentTrends = lazy(() => import("./pages/SentimentTrends"));
const Drift = lazy(() => import("./pages/Drift"));
const EventStudy = lazy(() => import("./pages/EventStudy"));
const Backtesting = lazy(() => import("./pages/Backtesting"));
const Predictor = lazy(() => import("./pages/Predictor"));
const ModelPerformance = lazy(() => import("./pages/ModelPerformance"));
const Notifications = lazy(() => import("./pages/Notifications"));
const Settings = lazy(() => import("./pages/Settings"));
const NotFound = lazy(() => import("./pages/NotFound"));

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="markets" element={<MarketOverview />} />
        <Route path="screener" element={<Screener />} />
        <Route path="watchlists" element={<Watchlists />} />
        <Route path="earnings" element={<Dashboard />} />
        <Route path="future" element={<FutureEarnings />} />
        <Route path="earnings/compare" element={<EarningsCompare />} />
        <Route path="news" element={<FinancialNews />} />
        <Route path="macro" element={<Macro />} />
        <Route path="valuation" element={<Valuation />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="sec" element={<SecFilings />} />
        <Route path="quant" element={<QuantLab />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="briefings" element={<Briefings />} />
        <Route path="paper/:tab?" element={<PaperTrading />} />
        <Route path="historical" element={<Historical />} />
        <Route path="settings" element={<Settings />} />
        {/* Research tools from the original transcript-analysis app */}
        {/* Rendered by Layout as kept-alive company tabs, not via <Outlet>. */}
        <Route path="stock/:ticker" element={null} />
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
        <Route path="notifications" element={<Notifications />} />
        <Route path="watchlist" element={<Navigate to="/watchlists" replace />} />
        <Route path="dashboard" element={<Navigate to="/" replace />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
