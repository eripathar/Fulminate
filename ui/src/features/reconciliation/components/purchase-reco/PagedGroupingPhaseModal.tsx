import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { formatMoney } from "../../../../shared/utils/formatting";
import { getReviewMembers, getReviewPage } from "../../reviewApi";
import type {
  PurchaseReviewSplitGroup,
  PurchaseReviewSplitMember,
  ReviewPhaseManifest,
} from "../../purchaseRecoRecords";
import {
  compactSelectedCount,
  isCompactSelected,
  type CompactSelection,
} from "./compactReviewDecisions";
import { PurchaseRecoModal } from "./PurchaseRecoModal";
import { VirtualReviewTable } from "./VirtualReviewTable";

const GROUP_PAGE_SIZE = 25;
const GROUP_CACHE_PAGES = 3;
const ESTIMATED_GROUP_HEIGHT = 430;
const GROUP_GAP = 16;

type GroupRow = PurchaseReviewSplitGroup & {
  position: number;
  row_key: string;
  member_ref?: string;
  member_count?: number;
  quick_select_modes?: string[];
};

type Props = {
  sessionId: string;
  manifest: ReviewPhaseManifest;
  selection: CompactSelection;
  applyDefaultSelection?: boolean;
  consolidateTaxableValue: boolean;
  consolidateTaxes: boolean;
  aggregateInvoiceValue: boolean;
  dateDefault: "" | "earliest" | "latest";
  dateSelections: Record<string, "earliest" | "latest" | "available" | "blank">;
  isBusy: boolean;
  onClose: () => void;
  onBack: () => void;
  onSkip: () => void;
  onToggle: (key: string, predicateMatch?: boolean) => void;
  onSelectPredicate: (predicate: "same_date" | "same_invoice_value" | "same_date_and_invoice_value") => void;
  onSelectAll: () => void;
  onClearAll: () => void;
  onToggleTaxableValue: (checked: boolean) => void;
  onToggleTaxes: (checked: boolean) => void;
  onToggleInvoiceValue: (checked: boolean) => void;
  onDateDefault: (selection: "" | "earliest" | "latest") => void;
  onDateSelection: (key: string, selection: "earliest" | "latest" | "available" | "blank") => void;
  onApply: () => void;
};

function measuredOffset(tree: Float64Array, position: number): number {
  let total = 0;
  for (let index = position; index > 0; index -= index & -index) total += tree[index];
  return (position * ESTIMATED_GROUP_HEIGHT) + total;
}

function updateMeasuredHeight(tree: Float64Array, position: number, delta: number) {
  for (let index = position + 1; index < tree.length; index += index & -index) tree[index] += delta;
}

function MeasuredGroupCard({
  position,
  top,
  onMeasure,
  children,
}: {
  position: number;
  top: number;
  onMeasure: (position: number, height: number) => void;
  children: ReactNode;
}) {
  const cardRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const card = cardRef.current;
    if (!card) return;
    const measure = () => onMeasure(position, card.getBoundingClientRect().height + GROUP_GAP);
    const observer = new ResizeObserver(measure);
    observer.observe(card);
    measure();
    return () => observer.disconnect();
  }, [onMeasure, position]);
  return <article ref={cardRef} className="purchase-prologue-group-card purchase-paged-group-card" style={{ top }}>{children}</article>;
}

function retainedDate(
  group: GroupRow,
  dateDefault: "" | "earliest" | "latest",
  dateSelections: Record<string, "earliest" | "latest" | "available" | "blank">,
): string {
  const dates = group.available_dates ?? [];
  const selection = dateSelections[group.row_key] ?? dateDefault;
  return !group.requires_date_selection ? dates[0] ?? ""
    : selection === "earliest" || selection === "available" ? dates[0] ?? ""
      : selection === "latest" ? dates[dates.length - 1] ?? ""
        : "";
}

function previewDate(
  group: GroupRow,
  dateDefault: "" | "earliest" | "latest",
  dateSelections: Record<string, "earliest" | "latest" | "available" | "blank">,
): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(retainedDate(group, dateDefault, dateSelections));
  return match ? `${match[3]}/${match[2]}/${match[1]}` : "-";
}

function normalizedInvoiceDate(value: string | undefined): string {
  const match = /^(\d{2})[-/](\d{2})[-/](\d{4})$/.exec(value ?? "");
  return match ? `${match[3]}-${match[2]}-${match[1]}` : value ?? "";
}

function GroupMembers({
  sessionId, scope, group, showFinalRow, consolidateTaxableValue, consolidateTaxes,
  aggregateInvoiceValue, dateDefault, dateSelections,
}: {
  sessionId: string;
  scope: string;
  group: GroupRow;
  showFinalRow: boolean;
  consolidateTaxableValue: boolean;
  consolidateTaxes: boolean;
  aggregateInvoiceValue: boolean;
  dateDefault: "" | "earliest" | "latest";
  dateSelections: Record<string, "earliest" | "latest" | "available" | "blank">;
}) {
  const loadPage = useCallback(async (start: number, limit: number) => {
    if (!group.member_ref) return [];
    const response = await getReviewMembers<PurchaseReviewSplitMember>({
      sessionId,
      scope,
      memberRef: group.member_ref,
      start,
      limit,
    });
    return response.rows.map((row) => ({
      ...row,
      row_key: String(row.row_id ?? row.source_row ?? row.position),
    }));
  }, [group.member_ref, scope, sessionId]);
  const selectedDate = retainedDate(group, dateDefault, dateSelections);

  return (
    <VirtualReviewTable<PurchaseReviewSplitMember & { position: number; row_key: string }>
      total={group.member_count ?? group.row_count}
      ariaLabel={`${group.title} members`}
      loadPage={loadPage}
      columns={<tr><th>Row</th><th>Date</th><th>Taxable</th><th>IGST</th><th>CGST</th><th>SGST</th><th>CESS</th><th>Invoice Value</th></tr>}
      footer={<tr className="purchase-prologue-conso-row" aria-hidden={!showFinalRow} style={{ visibility: showFinalRow ? "visible" : "hidden" }}>
        <td>&Sigma;</td><td>{previewDate(group, dateDefault, dateSelections)}</td>
        <td className="u-tabular-nums">{consolidateTaxableValue ? formatMoney(group.combined?.taxable_value) : "-"}</td>
        <td className="u-tabular-nums">{consolidateTaxes ? formatMoney(group.combined?.igst) : "-"}</td>
        <td className="u-tabular-nums">{consolidateTaxes ? formatMoney(group.combined?.cgst) : "-"}</td>
        <td className="u-tabular-nums">{consolidateTaxes ? formatMoney(group.combined?.sgst) : "-"}</td>
        <td className="u-tabular-nums">{consolidateTaxes ? formatMoney(group.combined?.cess) : "-"}</td>
        <td className="u-tabular-nums">{aggregateInvoiceValue ? formatMoney(group.combined?.invoice_value) : "-"}</td>
      </tr>}
      renderRow={(member) => <>
        <td>#{member.source_row}{group.blocked && member.document_type && <> · {member.document_type}</>}</td>
        <td className={normalizedInvoiceDate(member.invoice_date) === selectedDate ? "purchase-prologue-retained-date" : undefined}>{member.invoice_date || "-"}</td>
        <td className="u-tabular-nums">{formatMoney(member.taxable_value)}</td>
        <td className="u-tabular-nums">{formatMoney(member.igst)}</td>
        <td className="u-tabular-nums">{formatMoney(member.cgst)}</td>
        <td className="u-tabular-nums">{formatMoney(member.sgst)}</td>
        <td className="u-tabular-nums">{formatMoney(member.cess)}</td>
        <td className="u-tabular-nums">{formatMoney(member.invoice_value)}</td>
      </>}
    />
  );
}

export function PagedGroupingPhaseModal(props: Props) {
  const {
    sessionId, manifest, selection, applyDefaultSelection = true, consolidateTaxableValue, consolidateTaxes,
    aggregateInvoiceValue, dateDefault, dateSelections, isBusy, onClose, onBack, onSkip,
    onToggle, onSelectPredicate, onSelectAll, onClearAll, onToggleTaxableValue, onToggleTaxes,
    onToggleInvoiceValue, onDateDefault, onDateSelection, onApply,
  } = props;
  const cacheRef = useRef(new Map<number, readonly GroupRow[]>());
  const pendingRef = useRef(new Set<number>());
  const measuredHeightsRef = useRef(new Map<number, number>());
  const heightTreeRef = useRef(new Float64Array(manifest.total_count + 1));
  const windowRef = useRef<HTMLDivElement | null>(null);
  const frameRef = useRef<number | null>(null);
  const firstVisibleRef = useRef(0);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(448);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState("");
  const [quickSelectOpen, setQuickSelectOpen] = useState(false);
  const hasInitializedQuickSelectRef = useRef(false);
  if (heightTreeRef.current.length !== manifest.total_count + 1) {
    heightTreeRef.current = new Float64Array(manifest.total_count + 1);
    measuredHeightsRef.current.clear();
  }
  const offsetAt = (position: number) => measuredOffset(heightTreeRef.current, position);
  let low = 0;
  let high = Math.max(0, manifest.total_count - 1);
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (offsetAt(middle) <= scrollTop) low = middle;
    else high = middle - 1;
  }
  const firstIndex = Math.max(0, low - 1);
  let lastIndex = firstIndex;
  const renderThrough = scrollTop + viewportHeight + ESTIMATED_GROUP_HEIGHT;
  while (
    lastIndex < manifest.total_count
    && lastIndex - firstIndex < GROUP_PAGE_SIZE
    && offsetAt(lastIndex) < renderThrough
  ) lastIndex += 1;
  firstVisibleRef.current = low;
  const firstPage = Math.floor(firstIndex / GROUP_PAGE_SIZE) * GROUP_PAGE_SIZE;

  const loadGroupPage = useCallback(async (pageStart: number) => {
    if (pageStart < 0 || pageStart >= manifest.total_count || cacheRef.current.has(pageStart) || pendingRef.current.has(pageStart)) return;
    pendingRef.current.add(pageStart);
    try {
      const rows = Object.freeze((await getReviewPage<PurchaseReviewSplitGroup>({
        sessionId,
        phaseId: manifest.phase_id,
        scope: manifest.scope,
        start: pageStart,
        limit: GROUP_PAGE_SIZE,
      })).rows);
      const cache = cacheRef.current;
      cache.set(pageStart, rows);
      while (cache.size > GROUP_CACHE_PAGES) {
        const oldest = cache.keys().next().value as number | undefined;
        if (oldest === undefined) break;
        cache.delete(oldest);
      }
      setError("");
      setVersion((value) => value + 1);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load invoice groups.");
    } finally {
      pendingRef.current.delete(pageStart);
    }
  }, [manifest.phase_id, manifest.scope, manifest.total_count, sessionId]);

  useEffect(() => {
    void loadGroupPage(firstPage);
    void loadGroupPage(firstPage - GROUP_PAGE_SIZE);
    void loadGroupPage(firstPage + GROUP_PAGE_SIZE);
  }, [firstPage, loadGroupPage]);
  useEffect(() => {
    if (!applyDefaultSelection || hasInitializedQuickSelectRef.current) return;
    hasInitializedQuickSelectRef.current = true;
    onSelectPredicate("same_date_and_invoice_value");
  }, [applyDefaultSelection, onSelectPredicate]);
  useEffect(() => {
    const node = windowRef.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setViewportHeight(node.clientHeight || 448));
    observer.observe(node);
    setViewportHeight(node.clientHeight || 448);
    return () => observer.disconnect();
  }, []);
  void version;

  const measureGroup = useCallback((position: number, height: number) => {
    const next = Math.max(1, Math.ceil(height));
    const previous = measuredHeightsRef.current.get(position) ?? ESTIMATED_GROUP_HEIGHT;
    if (previous === next) return;
    measuredHeightsRef.current.set(position, next);
    const delta = next - previous;
    updateMeasuredHeight(heightTreeRef.current, position, delta);
    if (position < firstVisibleRef.current && windowRef.current) {
      windowRef.current.scrollTop += delta;
      setScrollTop((current) => Math.max(0, current + delta));
    }
    setVersion((value) => value + 1);
  }, []);

  const groups: GroupRow[] = [];
  for (let position = firstIndex; position < lastIndex; position += 1) {
    const pageStart = Math.floor(position / GROUP_PAGE_SIZE) * GROUP_PAGE_SIZE;
    const group = cacheRef.current.get(pageStart)?.[position - pageStart];
    if (group) groups.push(group);
  }
  const selectedCount = selection.mode === "predicate" && selection.predicate
    ? Math.max(0, Number(manifest.predicate_counts?.[selection.predicate] ?? 0) - selection.exclude.size + selection.include.size)
    : compactSelectedCount(selection, manifest.selectable_count);
  const canMerge = selectedCount > 0 && (consolidateTaxableValue || consolidateTaxes || aggregateInvoiceValue);

  return (
    <PurchaseRecoModal
      title="Multi-Row Invoice Grouping"
      subtitle={`${selectedCount} of ${manifest.total_count} selected`}
      width="wide"
      showEyebrow={false}
      onClose={onClose}
      headerActions={<div className="purchase-prologue-modal__actions"><button type="button" className="purchase-button purchase-button--ghost" onClick={onSkip}>Skip</button><button type="button" className="purchase-button purchase-button--primary" disabled={!canMerge || isBusy} onClick={onApply}>Merge selected as single rows</button></div>}
      actions={<button type="button" className="purchase-button purchase-button--ghost" onClick={onBack}><span aria-hidden="true">&larr;</span> Back</button>}
    >
      <div className="purchase-prologue-toggle-row">
        <span>Consolidate:</span>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={consolidateTaxableValue} onChange={(event) => onToggleTaxableValue(event.target.checked)} /><span>Taxable Value</span></label>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={consolidateTaxes} onChange={(event) => onToggleTaxes(event.target.checked)} /><span>Taxes</span></label>
        <label className="purchase-check purchase-check--subtle"><input className="ui-check__input" type="checkbox" checked={aggregateInvoiceValue} onChange={(event) => onToggleInvoiceValue(event.target.checked)} /><span>Invoice value</span></label>
      </div>
      <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact">
        <div className="purchase-prologue-quick-select">
          <span>Quick Select:</span>
          <div className="purchase-prologue-quick-select__menu-wrap">
            <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" aria-haspopup="menu" aria-expanded={quickSelectOpen} onClick={() => setQuickSelectOpen((open) => !open)}>
              {selection.predicate === "same_date" ? "Same Date" : selection.predicate === "same_invoice_value" ? "Same Invoice Value" : "Same Date + Invoice Value"} <span aria-hidden="true">▼</span>
            </button>
            {quickSelectOpen ? <div className="purchase-prologue-quick-select__menu" role="menu">
              {([
                ["same_date", "Same Date"],
                ["same_invoice_value", "Same Invoice Value"],
                ["same_date_and_invoice_value", "Same Date + Invoice Value"],
              ] as const).map(([predicate, label]) => <button key={predicate} type="button" role="menuitem" onClick={() => {
                setQuickSelectOpen(false);
                onSelectPredicate(predicate);
              }}>{label}</button>)}
            </div> : null}
          </div>
        </div>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onSelectAll}>Select All</button>
        <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={onClearAll} disabled={selectedCount === 0}>Clear All</button>
        <span>Retained date:</span>
        <button type="button" className={`purchase-button purchase-button--ghost purchase-button--small${dateDefault === "earliest" ? " purchase-prologue-date-choice--selected" : ""}`} aria-pressed={dateDefault === "earliest"} onClick={() => onDateDefault("earliest")}>Use Earliest for all</button>
        <button type="button" className={`purchase-button purchase-button--ghost purchase-button--small${dateDefault === "latest" ? " purchase-prologue-date-choice--selected" : ""}`} aria-pressed={dateDefault === "latest"} onClick={() => onDateDefault("latest")}>Use Latest for all</button>
      </div>
      <div
        ref={windowRef}
        className="purchase-paged-group-window"
        onScroll={(event) => {
          const next = event.currentTarget.scrollTop;
          if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
          frameRef.current = requestAnimationFrame(() => {
            frameRef.current = null;
            setScrollTop(next);
          });
        }}
      >
        <div className="purchase-paged-group-window__spacer" style={{ height: offsetAt(manifest.total_count) }}>
          {groups.map((group) => {
            const predicateMatch = Boolean(selection.predicate && group.quick_select_modes?.includes(selection.predicate));
            const selected = !group.blocked && isCompactSelected(selection, group.row_key, predicateMatch);
            const selectedDate = dateSelections[group.row_key] ?? dateDefault;
            return <MeasuredGroupCard key={group.row_key} position={group.position} top={offsetAt(group.position)} onMeasure={measureGroup}>
              <div className="purchase-prologue-group-card__header">
                <label className="purchase-prologue-group-card__selector"><input className="ui-check__input" type="checkbox" checked={selected} disabled={Boolean(group.blocked)} onChange={() => onToggle(group.row_key, predicateMatch)} /><span>{group.title}</span></label>
                <div className="purchase-prologue-group-card__meta"><span>{group.subtitle}</span>{group.mixed_dates ? <span className="purchase-prologue-warning">Mixed dates</span> : null}{group.blocked ? <span className="purchase-prologue-warning">{group.blocked_reason}</span> : null}</div>
              </div>
              <GroupMembers
                sessionId={sessionId} scope={manifest.scope} group={group} showFinalRow={selected}
                consolidateTaxableValue={consolidateTaxableValue} consolidateTaxes={consolidateTaxes}
                aggregateInvoiceValue={aggregateInvoiceValue} dateDefault={dateDefault} dateSelections={dateSelections}
              />
              {selected && group.requires_date_selection ? <div className="purchase-prologue-toggle-row purchase-prologue-toggle-row--compact"><span>Choose date:</span><button type="button" className={`purchase-button purchase-button--ghost purchase-button--small${selectedDate === "earliest" ? " purchase-prologue-date-choice--selected" : ""}`} aria-pressed={selectedDate === "earliest"} onClick={() => onDateSelection(group.row_key, "earliest")}>Earliest</button><button type="button" className={`purchase-button purchase-button--ghost purchase-button--small${selectedDate === "latest" ? " purchase-prologue-date-choice--selected" : ""}`} aria-pressed={selectedDate === "latest"} onClick={() => onDateSelection(group.row_key, "latest")}>Latest</button><strong>{selectedDate ? `Selected: ${previewDate(group, dateDefault, dateSelections)}` : "Required"}</strong></div> : null}
            </MeasuredGroupCard>;
          })}
        </div>
      </div>
      {error ? <div className="purchase-inline-error">{error} <button type="button" className="purchase-button purchase-button--ghost purchase-button--small" onClick={() => void loadGroupPage(firstPage)}>Retry</button></div> : null}
    </PurchaseRecoModal>
  );
}
