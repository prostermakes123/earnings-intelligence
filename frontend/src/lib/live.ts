import { useEffect, useState } from "react";

export interface LiveTick { price: number; time: number }

/** Latest trade for a ticker from the backend's live stream (Finnhub trades). Open only while `enabled`
 *  and the browser tab is visible, so hidden company tabs and background windows stream nothing. */
export function useLivePrice(ticker: string, enabled = true): LiveTick | null {
  const [tick, setTick] = useState<LiveTick | null>(null);
  const [visible, setVisible] = useState(document.visibilityState === "visible");
  useEffect(() => {
    const on = () => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  useEffect(() => {
    if (!enabled || !visible) return;
    const es = new EventSource(`/api/markets/live/${encodeURIComponent(ticker)}`);
    es.onmessage = (e) => { const d = JSON.parse(e.data); setTick({ price: d.price, time: d.time }); };
    return () => es.close(); // EventSource reconnects by itself on network errors
  }, [ticker, enabled, visible]);
  return tick;
}
