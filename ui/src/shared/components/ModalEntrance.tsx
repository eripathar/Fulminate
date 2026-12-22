import { forwardRef, type ComponentPropsWithoutRef, type CSSProperties } from "react";

export const MODAL_ENTRANCE_DURATION_MS = 800;
export const MODAL_CONTENT_REVEAL_PERCENT = 30;
export const MODAL_EXIT_FADE_DURATION_MS = 90;
export const MODAL_PULSE_DURATION_MS = 1850;
export const MODAL_PULSE_THICKNESS_PX = 1;
export const MODAL_PULSE_TAIL_START_PERCENT = 0;

type ModalEntranceProps = ComponentPropsWithoutRef<"div"> & {
  enabled: boolean;
  isClosing?: boolean;
  pulseEnabled?: boolean;
  frameEnabled?: boolean;
  entranceDurationMs?: number;
  exitDurationMs?: number;
};

export const ModalEntrance = forwardRef<HTMLDivElement, ModalEntranceProps>(function ModalEntrance({
  children,
  className,
  enabled,
  isClosing = false,
  pulseEnabled = false,
  frameEnabled = true,
  entranceDurationMs = MODAL_ENTRANCE_DURATION_MS,
  exitDurationMs = MODAL_EXIT_FADE_DURATION_MS,
  style,
  ...props
}, ref) {
  const revealDelayMs = entranceDurationMs * (MODAL_CONTENT_REVEAL_PERCENT / 100);
  const pulseDelayMs = revealDelayMs + entranceDurationMs * 1.5;
  const pulseEdgeDurationMs = MODAL_PULSE_DURATION_MS / 4;
  const animationStyle = {
    "--modal-entrance-duration": `${entranceDurationMs}ms`,
    "--modal-content-reveal-delay": `${revealDelayMs}ms`,
    "--modal-content-reveal-duration": `${revealDelayMs}ms`,
    "--modal-exit-fade-duration": `${exitDurationMs}ms`,
    "--modal-pulse-duration": `${MODAL_PULSE_DURATION_MS}ms`,
    "--modal-pulse-delay": `${pulseDelayMs}ms`,
    "--modal-pulse-edge-duration": `${pulseEdgeDurationMs}ms`,
    "--modal-pulse-bottom-delay": `${pulseDelayMs + pulseEdgeDurationMs}ms`,
    "--modal-pulse-left-delay": `${pulseDelayMs + pulseEdgeDurationMs * 2}ms`,
    "--modal-pulse-top-delay": `${pulseDelayMs + pulseEdgeDurationMs * 3}ms`,
    "--modal-pulse-thickness": `${MODAL_PULSE_THICKNESS_PX}px`,
    "--modal-pulse-tail-start": `${MODAL_PULSE_TAIL_START_PERCENT}%`,
    ...style,
  } as CSSProperties;

  const classes = [
    className,
    "modal-entrance",
    enabled ? "modal-entrance--enabled" : "",
    enabled && !frameEnabled ? "modal-entrance--frameless" : "",
    enabled && isClosing ? "modal-entrance--closing" : "",
  ].filter(Boolean).join(" ");

  return (
    <div {...props} ref={ref} className={classes} style={animationStyle}>
      {enabled && frameEnabled ? (
        <>
          <span className="modal-entrance__edges" aria-hidden="true" />
          <span className="modal-entrance__corner modal-entrance__corner--top-left" aria-hidden="true" />
          <span className="modal-entrance__corner modal-entrance__corner--top-right" aria-hidden="true" />
          <span className="modal-entrance__corner modal-entrance__corner--bottom-left" aria-hidden="true" />
          <span className="modal-entrance__corner modal-entrance__corner--bottom-right" aria-hidden="true" />
          {pulseEnabled && !isClosing ? (
            <span className="modal-entrance__pulse" aria-hidden="true">
              <span className="modal-entrance__pulse-edge modal-entrance__pulse-edge--right" />
              <span className="modal-entrance__pulse-edge modal-entrance__pulse-edge--bottom" />
              <span className="modal-entrance__pulse-edge modal-entrance__pulse-edge--left" />
              <span className="modal-entrance__pulse-edge modal-entrance__pulse-edge--top" />
            </span>
          ) : null}
        </>
      ) : null}
      <div className={enabled ? "modal-entrance__content" : undefined}>{children}</div>
    </div>
  );
});
