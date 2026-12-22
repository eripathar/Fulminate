import { useEffect, useRef, useState } from "react";
import { createUpcomingInstrument, type UpcomingInstrumentRenderer } from "./upcomingInstrumentRenderer";
import "./upcomingInstrument.css";

export function UpcomingInstrument({ visible = true }: { visible?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const engine = useRef<UpcomingInstrumentRenderer | null>(null);
  const hovered = useRef(false);
  const visibleRef = useRef(visible);
  const [active, setActive] = useState(false);

  useEffect(() => {
    visibleRef.current = visible;
    const renderer = engine.current;
    if (!visible) renderer?.returnToHourglass();
    renderer?.setPlaying(visible && !window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }, [visible]);

  useEffect(() => {
    const target = canvas.current;
    const control = button.current;
    if (!target || !control) return;
    const hero = control.closest<HTMLElement>(".tu-hero");
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const syncGlassAppearance = () => {
      const style = getComputedStyle(target);
      engine.current?.setGlassAppearance({
        outline: style.getPropertyValue("--color-hourglass-outline").trim(),
        reflection: style.getPropertyValue("--color-hourglass-reflection").trim(),
        outlineWidth: Number(style.getPropertyValue("--hourglass-outline-width")),
      });
    };
    const init = (seconds = 0) => {
      engine.current?.destroy();
      engine.current = null;
      setActive(false);
      if (!target.getContext("2d")) return; // Keep the rest of the panel usable.
      let wasUdukkai = false;
      engine.current = createUpcomingInstrument(target, {
        reducedMotion: motion.matches,
        onFrame: (state) => {
          hero?.style.setProperty("--tu-announcement-impact", String(state.impact));
          if (state.udukkai !== wasUdukkai) {
            wasUdukkai = state.udukkai;
            setActive(wasUdukkai);
          }
        },
      });
      engine.current.setHovered(hovered.current);
      if (!visibleRef.current) engine.current.setPlaying(false);
      if (seconds) engine.current.seek(seconds);
      syncGlassAppearance();
    };
    init();
    // Preserve elapsed time on OS preference changes; do not restart on feed refresh.
    const onMotion = () => init(engine.current?.getState().seconds ?? 0);
    const onMove = (event: PointerEvent) => {
      if (!hero || event.pointerType !== "mouse" || motion.matches) return;
      const r = hero.getBoundingClientRect();
      if (!r.width || !r.height) return;
      hero.style.setProperty("--tu-spot-x", `${100 * (event.clientX - r.left) / r.width}%`);
      hero.style.setProperty("--tu-spot-y", `${100 * (event.clientY - r.top) / r.height}%`);
    };
    motion.addEventListener("change", onMotion);
    hero?.addEventListener("pointermove", onMove);
    const themeObserver = new MutationObserver(syncGlassAppearance);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      themeObserver.disconnect();
      motion.removeEventListener("change", onMotion);
      hero?.removeEventListener("pointermove", onMove);
      engine.current?.destroy();
      engine.current = null;
      ["--tu-announcement-impact", "--tu-spot-x", "--tu-spot-y"].forEach(name => hero?.style.removeProperty(name));
    };
  }, []);

  function setHover(value: boolean) {
    hovered.current = value;
    engine.current?.setHovered(value);
  }

  return <button
    ref={button}
    className="tu-animation"
    type="button"
    data-udukkai={active}
    aria-label={active ? "Return to hourglass" : "Play Udukkai announcement animation"}
    aria-pressed={active}
    onPointerEnter={event => {
      if (event.pointerType === "mouse") setHover(true);
    }}
    onPointerLeave={() => setHover(false)}
    onClick={event => {
      event.stopPropagation();
      const renderer = engine.current;
      if (renderer?.getState().udukkai) renderer.returnToHourglass();
      else renderer?.playUdukkai();
    }}
    onKeyDown={event => {
      if (event.key === "Escape" && engine.current?.getState().udukkai) {
        event.preventDefault();
        event.stopPropagation();
        engine.current.returnToHourglass();
      }
    }}
  >
    <canvas ref={canvas} width={780} height={648} aria-hidden="true" />
  </button>;
}
