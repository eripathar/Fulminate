import "../../styles/spotlight-cue.css";

export function prefersReducedMotion() {
  return matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Sweep the short accent cue over an element. Returns a function that removes it early. */
export function cueTarget(target: Element): () => void {
  const controller = new AbortController();
  const stop = () => controller.abort();
  if (prefersReducedMotion()) return stop;
  const effect = document.createElement("span");
  effect.className = "fulminate-guide-cue";
  effect.setAttribute("aria-hidden", "true");
  const update = () => {
    const rect = target.getBoundingClientRect();
    const left = Math.max(0, rect.left);
    const top = Math.max(0, rect.top);
    Object.assign(effect.style, {
      left: left + "px",
      top: top + "px",
      width: Math.max(0, Math.min(innerWidth, rect.right) - left) + "px",
      height: Math.max(0, Math.min(innerHeight, rect.bottom) - top) + "px",
    });
  };
  effect.style.borderRadius = getComputedStyle(target).borderRadius || "6px";
  update();
  controller.signal.addEventListener("abort", () => effect.remove(), { once: true });
  window.addEventListener("scroll", update, { capture: true, passive: true, signal: controller.signal });
  window.addEventListener("resize", update, { passive: true, signal: controller.signal });
  effect.addEventListener("animationend", (event) => {
    if (event.target === effect && !event.pseudoElement) controller.abort();
  });
  document.body.append(effect);
  return stop;
}
