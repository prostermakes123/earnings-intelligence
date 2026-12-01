import { Link } from "react-router-dom";
import { Compass } from "lucide-react";

export default function NotFound() {
  return (
    <div className="panel flex flex-col items-center justify-center gap-3 px-6 py-24 text-center">
      <div className="rounded-full border border-line bg-white/[0.02] p-3 text-faint">
        <Compass size={20} />
      </div>
      <h1 className="text-[18px] font-semibold text-ink">Page not found</h1>
      <p className="max-w-md text-[12px] leading-relaxed text-muted">
        The route you requested does not exist in this build. Use the navigation to return to a working view.
      </p>
      <div className="flex items-center gap-3">
        <Link to="/" className="text-[12px] font-medium text-accent hover:underline">
          Dashboard
        </Link>
        <Link to="/companies" className="text-[12px] font-medium text-accent hover:underline">
          Companies
        </Link>
        <Link to="/analyzer" className="text-[12px] font-medium text-accent hover:underline">
          Analyzer
        </Link>
      </div>
    </div>
  );
}
