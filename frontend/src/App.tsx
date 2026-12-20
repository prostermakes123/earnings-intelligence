import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import Overview from "./pages/Overview";
import Dashboard from "./pages/Dashboard";
import Historical from "./pages/Historical";
import FutureEarnings from "./pages/FutureEarnings";
import EarningsCompare from "./pages/EarningsCompare";
import MarketOverview from "./pages/MarketOverview";
import Screener from "./pages/Screener";
import Watchlists from "./pages/Watchlists";
import FinancialNews from "./pages/FinancialNews";
import Macro from "./pages/Macro";
import Portfolio from "./pages/Portfolio";
import Valuation from "./pages/Valuation";
import Assistant from "./pages/Assistant";
import SecFilings from "./pages/SecFilings";
import QuantLab from "./pages/QuantLab";
import Budgeting from "./pages/Budgeting";
import NetWorth from "./pages/NetWorth";
import Alerts from "./pages/Alerts";
import Briefings from "./pages/Briefings";
import PaperTrading from "./pages/PaperTrading";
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
import Notifications from "./pages/Notifications";
import Settings from "./pages/Settings";
import NotFound from "./pages/NotFound";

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
        <Route path="portfolio" element={<Portfolio />} />
        <Route path="valuation" element={<Valuation />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="sec" element={<SecFilings />} />
        <Route path="quant" element={<QuantLab />} />
        <Route path="budget" element={<Budgeting />} />
        <Route path="networth" element={<NetWorth />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="briefings" element={<Briefings />} />
        <Route path="paper/:tab?" element={<PaperTrading />} />
        <Route path="historical" element={<Historical />} />
        <Route path="settings" element={<Settings />} />
        {/* Research tools from the original transcript-analysis app */}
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
