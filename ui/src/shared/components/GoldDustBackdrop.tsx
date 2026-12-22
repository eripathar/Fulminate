import { useEffect, useRef } from "react";

type GoldDustBackdropProps = {
  className?: string;
  particleCount?: number;
  showCenterGlow?: boolean;
  showCenterBox?: boolean;
};

type Particle = {
  x: number;
  y: number;
  size: number;
  speedX: number;
  speedY: number;
  opacity: number;
};

function createParticle(width: number, height: number): Particle {
  return {
    x: Math.random() * width,
    y: Math.random() * height,
    size: Math.random() * 0.9 + 0.1,
    speedX: (Math.random() - 0.5) * 0.2,
    speedY: (Math.random() - 0.5) * 0.2,
    opacity: Math.random() * 0.3 + 0.2,
  };
}

export function GoldDustBackdrop({
  className = "",
  particleCount = 84,
  showCenterGlow = true,
  showCenterBox = false,
}: GoldDustBackdropProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const root = rootRef.current;
    const canvas = canvasRef.current;
    if (!root || !canvas) {
      return;
    }

    const context = canvas.getContext("2d");
    if (!context) {
      return;
    }

    let frameId = 0;
    let particles: Particle[] = [];
    let accentColor = "#d4af37";
    let inViewport = true;
    const reducedMotionQuery = typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : null;

    const isMotionPaused = () => {
      const html = document.documentElement;
      if (html.dataset.smootherTransitions === "false") {
        return true;
      }
      if (html.dataset.respectSystemMotion !== "false" && reducedMotionQuery?.matches) {
        return true;
      }
      return false;
    };

    const canAnimate = () => !document.hidden && inViewport && !isMotionPaused();

    const updateAccentColor = () => {
      accentColor = getComputedStyle(root).getPropertyValue("--color-accent-fill").trim() || "#d4af37";
    };

    const resizeCanvas = () => {
      const { width, height } = root.getBoundingClientRect();
      const nextWidth = Math.max(1, Math.round(width));
      const nextHeight = Math.max(1, Math.round(height));
      canvas.width = nextWidth;
      canvas.height = nextHeight;
      particles = Array.from({ length: particleCount }, () => createParticle(nextWidth, nextHeight));
    };

    const renderFrame = (advance: boolean) => {
      const width = canvas.width;
      const height = canvas.height;
      context.clearRect(0, 0, width, height);

      for (const particle of particles) {
        if (advance) {
          particle.x += particle.speedX;
          particle.y += particle.speedY;

          if (particle.x < 0) particle.x = width;
          if (particle.x > width) particle.x = 0;
          if (particle.y < 0) particle.y = height;
          if (particle.y > height) particle.y = 0;
        }

        context.beginPath();
        context.arc(particle.x, particle.y, particle.size, 0, Math.PI * 2);
        context.globalAlpha = particle.opacity;
        context.fillStyle = accentColor;
        context.fill();
      }
      context.globalAlpha = 1;
    };

    const stopLoop = () => {
      if (frameId) {
        window.cancelAnimationFrame(frameId);
        frameId = 0;
      }
    };

    const draw = () => {
      frameId = 0;
      const animate = canAnimate();
      renderFrame(animate);
      if (animate) {
        frameId = window.requestAnimationFrame(draw);
      }
    };

    const syncLoop = () => {
      if (canAnimate()) {
        if (!frameId) {
          frameId = window.requestAnimationFrame(draw);
        }
      } else {
        stopLoop();
        if (!document.hidden && inViewport) {
          renderFrame(false);
        }
      }
    };

    const resizeObserver = new ResizeObserver(() => {
      resizeCanvas();
      syncLoop();
    });
    const intersectionObserver = typeof IntersectionObserver !== "undefined"
      ? new IntersectionObserver((entries) => {
          inViewport = entries.some((entry) => entry.isIntersecting);
          syncLoop();
        })
      : null;
    const themeObserver = new MutationObserver(() => {
      updateAccentColor();
      syncLoop();
    });
    resizeObserver.observe(root);
    intersectionObserver?.observe(root);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme", "data-accent", "data-smoother-transitions", "data-respect-system-motion"],
    });
    document.addEventListener("visibilitychange", syncLoop);
    reducedMotionQuery?.addEventListener?.("change", syncLoop);
    updateAccentColor();
    resizeCanvas();
    draw();

    return () => {
      resizeObserver.disconnect();
      intersectionObserver?.disconnect();
      themeObserver.disconnect();
      document.removeEventListener("visibilitychange", syncLoop);
      reducedMotionQuery?.removeEventListener?.("change", syncLoop);
      stopLoop();
    };
  }, [particleCount]);

  return (
    <div ref={rootRef} className={`gold-dust ${className}`.trim()} aria-hidden="true">
      <div className="gold-dust__atmosphere" />
      {showCenterGlow ? (
        <div className="gold-dust__center">
          <div className="gold-dust__pulse" />
        </div>
      ) : null}
      <canvas ref={canvasRef} className="gold-dust__canvas" />
      {showCenterBox ? (
        <div className="gold-dust__center">
          <div className="gold-dust__box">
            <div className="gold-dust__box-inner" />
          </div>
        </div>
      ) : null}
    </div>
  );
}
