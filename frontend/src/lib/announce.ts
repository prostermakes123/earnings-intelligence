// Speaks a short result ("Saved", "Cycle finished") to screen readers via the live region in Layout.
export function announce(message: string) {
  const el = document.getElementById("live-region");
  if (!el) return;
  el.textContent = "";
  window.setTimeout(() => { el.textContent = message; }, 50);
}
