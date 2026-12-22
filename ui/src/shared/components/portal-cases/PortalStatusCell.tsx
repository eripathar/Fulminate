import { type ReactNode } from "react";

export type PortalStatusTone = "success" | "warning" | "danger" | "neutral";

export function PortalStatusCell({ primary, secondary, tone = "neutral", secondaryTitle }: {
  primary: ReactNode; secondary?: ReactNode; tone?: PortalStatusTone; secondaryTitle?: string;
}) {
  return <div className={secondary ? "portal-status-cell" : "portal-status-cell portal-status-cell--single"}>
    <span className={`portal-status portal-status--${tone}`}>{primary}</span>
    {secondary ? <span className="portal-status-cell__secondary" title={secondaryTitle}>{secondary}</span> : null}
  </div>;
}
