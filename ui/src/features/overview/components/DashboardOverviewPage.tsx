import { useEffect, useRef, type ReactNode } from "react";
import { FastForward, Sigma } from "lucide-react";
import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";
import type { AppStatusCategory } from "../../../app/status/AppStatusContext";
import { isScopedRemote } from "../../../api/runtimeMode";
import type { RecoKind } from "../../reconciliation/records";

type DashboardOverviewPageProps = {
  onOpenReco: (kind: RecoKind) => void;
  pushStatus: (category: AppStatusCategory, message: string) => void;
  onOpenConso: (key: ConsoKey) => void;
  onLaunchConso: (key: ConsoKey, validate: boolean) => void;
  ledgerSlot?: ReactNode;
  onOpenRefundWorkbook: () => void;
  onOpenAppeals: () => void;
  onOpenRefundStatus: () => void;
  onOpenNotices: () => void;
  onLaunchGstr9: () => void;
  noticesAvailable: boolean;
  consoBusy: boolean;
  gstr1Vs3bBusy: boolean;
  refundBusy: boolean;
};

type ConsoKey = "gstr1" | "gstr2b" | "gstr3b";

type RecoRow =
  | { label: string; kind: "gstr1_vs_3b" | "gstr3b_vs_2b" | "purchase_vs_2b" | "sales_vs_gstr1" | "random_reco" | "outward_vs_ewb_einv"; disabled?: false; spanFull?: false; ariaLabel?: string }
  | { label: string; kind: null; disabled: true; spanFull?: boolean; ariaLabel: string };

const consoRows = [
  // { key: "gstr1" as const, label: "GSTR 1" },
  { key: "gstr2b" as const, label: "GSTR 2B" },
  { key: "gstr3b" as const, label: "GSTR 3B" },
] satisfies ReadonlyArray<{ key: ConsoKey; label: string }>;

const recoRows: RecoRow[] = [
  // { label: "GSTR 1 vs 3B", kind: "gstr1_vs_3b" },
  { label: "GSTR 1 vs Books", kind: "sales_vs_gstr1" },
  // { label: "GSTR 2B vs 3B", kind: "gstr3b_vs_2b" },
  { label: "GSTR 2B vs Books", kind: "purchase_vs_2b" },
  { label: "EWB / EINV", kind: "outward_vs_ewb_einv" },
  { label: "Random", kind: "random_reco" },
];

type ExtraAction = "appeals" | "refund" | "refund-status" | "notices" | "notice-dump" | "gstr8a";

const extraRows: Array<{ label: string; action: ExtraAction; disabled?: boolean; spanFull?: boolean }> = [
  { label: "Appeal Status", action: "appeals" as const },
  { label: "Notice Status", action: "notices" as const },
  // { label: "Refunds WB", action: "refund" as const },
  { label: "Refund Status", action: "refund-status" as const },
  { label: "GSTR 8A vs 2B", action: "gstr8a" as const },
  { label: "Annual Package", action: "notice-dump" as const },
];

export function DashboardOverviewPage({
  onOpenReco,
  pushStatus,
  onOpenConso,
  onLaunchConso,
  ledgerSlot,
  onOpenRefundWorkbook,
  onOpenAppeals,
  onOpenRefundStatus,
  onOpenNotices,
  onLaunchGstr9,
  noticesAvailable,
  consoBusy,
  gstr1Vs3bBusy,
  refundBusy,
}: DashboardOverviewPageProps) {
  const consoButtonRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const recoButtonRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const consoCycleIndexRef = useRef(-1);
  const recoCycleIndexRef = useRef(-1);

  const runConsoAction = (action: () => void, fallbackMessage: string) => {
    void Promise.resolve(action()).catch((error) => {
      pushStatus("GENERAL_ERROR", error instanceof Error ? error.message : fallbackMessage);
    });
  };

  useEffect(() => {
    const isEditableTarget = (target: EventTarget | null) => {
      if (!(target instanceof HTMLElement)) {
        return false;
      }
      const tagName = target.tagName;
      return target.isContentEditable || tagName === "INPUT" || tagName === "TEXTAREA" || tagName === "SELECT";
    };

    const focusNext = (refs: Array<HTMLElement | null>, indexRef: { current: number }) => {
      const focusable = refs.filter((ref): ref is HTMLElement => Boolean(ref));
      if (!focusable.length) {
        return;
      }
      indexRef.current = (indexRef.current + 1) % focusable.length;
      focusable[indexRef.current]?.focus();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || isEditableTarget(event.target)) {
        return;
      }

      const key = event.key.toLowerCase();
      if (key === "c") {
        event.preventDefault();
        focusNext(consoButtonRefs.current, consoCycleIndexRef);
        return;
      }

      if (key === "r") {
        event.preventDefault();
        focusNext(recoButtonRefs.current, recoCycleIndexRef);
        return;
      }

    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <section className="dashboard-page" data-testid="dashboard-page">
      <div className="dashboard-home-grid ui-auto-grid ui-auto-grid--dashboard ui-four-column-grid">
        <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact">
          <div className="glass-panel__shine" />
            <div className="dashboard-panel__header ui-section-header">
              <h2 className="dashboard-panel__title">
              <Sigma aria-hidden="true" />
              <span>Conso</span>
              </h2>
            </div>

          <div className="dashboard-launcher-list">
            {consoRows.map((row) => (
              <div
                key={row.key}
                className="dashboard-conso-row"
              >
                <button
                  ref={(node) => {
                    consoButtonRefs.current[consoRows.findIndex((entry) => entry.key === row.key)] = node;
                  }}
                  className="dashboard-conso-row__main"
                  type="button"
                  disabled={consoBusy}
                  onClick={() => onOpenConso(row.key)}
                >
                  <span className="dashboard-conso-row__label">{row.label}</span>
                </button>
                <button
                  className="dashboard-conso-row__quick"
                  type="button"
                  title={`Quick export ${row.label} Conso`}
                  aria-label={`Quick export ${row.label} Conso`}
                  disabled={consoBusy}
                  onClick={() => runConsoAction(
                    () => onLaunchConso(row.key, true),
                    `${row.label} Conso export failed.`,
                  )}
                >
                  <FastForward aria-hidden="true" />
                  <span className="dashboard-conso-row__quick-pulse" aria-hidden="true">
                    <span className="dashboard-conso-row__quick-pulse-edge dashboard-conso-row__quick-pulse-edge--right" />
                    <span className="dashboard-conso-row__quick-pulse-edge dashboard-conso-row__quick-pulse-edge--bottom" />
                    <span className="dashboard-conso-row__quick-pulse-edge dashboard-conso-row__quick-pulse-edge--left" />
                    <span className="dashboard-conso-row__quick-pulse-edge dashboard-conso-row__quick-pulse-edge--top" />
                  </span>
                </button>
              </div>
            ))}
          </div>
        </section>

        <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact">
          <div className="glass-panel__shine" />
          <div className="dashboard-panel__header ui-section-header">
            <h2 className="dashboard-panel__title">
              <WorkspaceIcon name="rebase_edit" />
              <span>Reco</span>
            </h2>
          </div>

          <div className="dashboard-launcher-list dashboard-launcher-list--reco">
            {recoRows.map((row) => (
              <button
                key={row.label}
                ref={(node) => {
                  const index = recoRows.findIndex((entry) => entry.label === row.label);
                  recoButtonRefs.current[index] = node;
                }}
                className={`dashboard-launcher-card${row.disabled ? " dashboard-launcher-card--inactive" : ""}${row.spanFull ? " dashboard-launcher-card--span-full" : ""}`}
                type="button"
                aria-label={"ariaLabel" in row ? row.ariaLabel : undefined}
                disabled={Boolean(row.disabled) || gstr1Vs3bBusy}
                onClick={() => {
                  if (row.disabled || !row.kind) {
                    return;
                  }
                  onOpenReco(row.kind);
                }}
              >
                {row.label ? <span className="dashboard-launcher-card__label">{row.label}</span> : null}
              </button>
            ))}
          </div>
        </section>

        {ledgerSlot}

        <section className="glass-panel ui-panel dashboard-panel dashboard-panel--compact">
          <div className="glass-panel__shine" />
          <div className="dashboard-panel__header ui-section-header">
            <h2 className="dashboard-panel__title">
              <WorkspaceIcon name="inventory_2" />
              <span>Extras</span>
            </h2>
          </div>

          <div className="dashboard-launcher-list dashboard-launcher-list--reco">
            {extraRows.filter((row) => !isScopedRemote() && (!(["notices", "refund-status"] as ExtraAction[]).includes(row.action) || noticesAvailable)).map((row) => (
              <button
                key={row.label}
                className={`dashboard-launcher-card${row.disabled ? " dashboard-launcher-card--inactive" : ""}${row.spanFull ? " dashboard-launcher-card--span-full" : ""}`}
                type="button"
                title={row.action === "notice-dump" ? "Prepare GSTR-9 or notice/audit files for FY 2025-26" : row.disabled ? "Coming soon" : undefined}
                disabled={Boolean(row.disabled) || refundBusy}
                onClick={() => {
                  if (row.action === "refund") {
                    void Promise.resolve(onOpenRefundWorkbook()).catch((error) => {
                      pushStatus("GENERAL_ERROR", error instanceof Error ? error.message : "Refund workbook failed to start.");
                    });
                  }
                  if (row.action === "appeals") {
                    onOpenAppeals();
                  }
                  if (row.action === "refund-status") onOpenRefundStatus();
                  if (row.action === "notices") {
                    onOpenNotices();
                  }
                  if (row.action === "gstr8a") onOpenReco("gstr8a_vs_2b");
                  if (row.action === "notice-dump") onLaunchGstr9();
                }}
              >
                <span className="dashboard-launcher-card__label">{row.label}</span>
              </button>
            ))}
          </div>
        </section>
      </div>
    </section>
  );
}
