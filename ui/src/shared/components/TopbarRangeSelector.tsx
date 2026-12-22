import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

const FOCUS_DATE_FROM_EVENT = "gst:focus-date-from";

export type TopbarRangeChip = {
  key: string;
  label: string;
  ariaLabel?: string;
  muted?: boolean;
  onSelect: () => void;
};

type TopbarRangeSelectorProps = {
  hostId?: string;
  fromValue: string;
  toValue: string;
  fromPlaceholder: string;
  toPlaceholder: string;
  fromLabel?: string;
  toLabel?: string;
  monthLabel?: string;
  yearLabel?: string;
  monthChips: TopbarRangeChip[];
  yearChips: TopbarRangeChip[];
  onFromChange: (value: string) => void;
  onToChange: (value: string) => void;
  onCommit: (closePanel: boolean, nextValues?: { fromValue?: string; toValue?: string }) => boolean | void;
  onFromCommit: () => boolean;
  onDismiss: () => void;
  onMonthBack: () => void;
  onMonthForward: () => void;
  onYearBack: () => void;
  onYearForward: () => void;
  disableMonthBack: boolean;
  disableMonthForward: boolean;
  disableYearBack: boolean;
  disableYearForward: boolean;
};

export function TopbarRangeSelector({
  hostId,
  fromValue,
  toValue,
  fromPlaceholder,
  toPlaceholder,
  fromLabel = "From",
  toLabel = "To",
  monthLabel = "Month",
  yearLabel = "Year",
  monthChips,
  yearChips,
  onFromChange,
  onToChange,
  onCommit,
  onFromCommit,
  onDismiss,
  onMonthBack,
  onMonthForward,
  onYearBack,
  onYearForward,
  disableMonthBack,
  disableMonthForward,
  disableYearBack,
  disableYearForward,
}: TopbarRangeSelectorProps) {
  const shellRef = useRef<HTMLDivElement | null>(null);
  const quickSelectRef = useRef<HTMLDivElement | null>(null);
  const fromInputRef = useRef<HTMLInputElement | null>(null);
  const toInputRef = useRef<HTMLInputElement | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [host, setHost] = useState<HTMLElement | null>(null);
  const [editingField, setEditingField] = useState<"from" | "to" | null>(null);
  const [editedFields, setEditedFields] = useState<{ from: boolean; to: boolean }>({ from: false, to: false });

  function dismissPanel() {
    onDismiss();
    closePanel();
  }

  function closePanel() {
    setIsOpen(false);
    setEditingField(null);
    setEditedFields({ from: false, to: false });
    fromInputRef.current?.blur();
    toInputRef.current?.blur();
  }

  function beginEdit(field: "from" | "to") {
    setEditingField(field);
    setEditedFields((current) => ({ ...current, [field]: false }));
  }

  function finishFieldWithoutEdit(field: "from" | "to") {
    setEditingField((current) => (current === field ? null : current));
    setEditedFields((current) => ({ ...current, [field]: false }));
  }

  function commitUsingCurrentFromAsTo() {
    const committed = onCommit(true, { toValue: fromValue });
    if (committed !== false) {
      closePanel();
    }
  }

  useEffect(() => {
    if (!hostId || typeof document === "undefined") {
      setHost(null);
      return;
    }
    setHost(document.getElementById(hostId));
  }, [hostId]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }

    function handlePointerDown(event: PointerEvent) {
      if (!quickSelectRef.current?.contains(event.target as Node)) {
        dismissPanel();
      }
    }

    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [isOpen, onDismiss]);

  useEffect(() => {
    function handleFocusFromShortcut() {
      beginEdit("from");
      setIsOpen(true);
      window.setTimeout(() => {
        fromInputRef.current?.focus();
        fromInputRef.current?.select();
      }, 0);
    }

    window.addEventListener(FOCUS_DATE_FROM_EVENT, handleFocusFromShortcut);
    return () => window.removeEventListener(FOCUS_DATE_FROM_EVENT, handleFocusFromShortcut);
  }, []);

  const content = useMemo(
    () => (
      <div ref={shellRef} className={`topbar-range-selector${isOpen ? " topbar-range-selector--open" : ""}`}>
        <div className="topbar-range-selector__panel">
          <div className="topbar-range-selector__fields">
            <label className="topbar-range-selector__field">
              <span className="topbar-range-selector__field-label">{fromLabel}</span>
              <input
                ref={fromInputRef}
                className="topbar-range-selector__input"
                value={editingField === "from" && !editedFields.from ? "" : fromValue}
                placeholder={editingField === "from" && !editedFields.from ? fromValue || fromPlaceholder : fromPlaceholder}
                onMouseDown={() => {
                  beginEdit("from");
                  setIsOpen(true);
                }}
                onFocus={() => {
                  beginEdit("from");
                  setIsOpen(true);
                }}
                onClick={() => {
                  beginEdit("from");
                  setIsOpen(true);
                }}
                onChange={(event) => {
                  setEditedFields((current) => ({ ...current, from: true }));
                  onFromChange(event.target.value);
                  setIsOpen(true);
                }}
                onBlur={() => {
                  if (editedFields.from && onFromCommit()) closePanel();
                }}
                onKeyDown={(event) => {
                  if ((event.key === "Enter" || (event.key === "Tab" && !event.shiftKey)) && onFromCommit()) {
                    event.preventDefault();
                    closePanel();
                    return;
                  }
                  if (event.key === "Enter") {
                    event.preventDefault();
                    if (!editedFields.from) {
                      finishFieldWithoutEdit("from");
                    }
                    beginEdit("to");
                    toInputRef.current?.focus();
                    return;
                  }
                  if (event.key === "Tab" && !event.shiftKey) {
                    event.preventDefault();
                    if (!editedFields.from) {
                      finishFieldWithoutEdit("from");
                    }
                    beginEdit("to");
                    toInputRef.current?.focus();
                    return;
                  }
                  if (event.key === "Escape") {
                    event.preventDefault();
                    dismissPanel();
                  }
                }}
                aria-label={`${fromLabel} period`}
              />
            </label>

            <span className="topbar-range-selector__arrow" aria-hidden="true">
              {">"}
            </span>

            <label className="topbar-range-selector__field">
              <span className="topbar-range-selector__field-label">{toLabel}</span>
              <input
                ref={toInputRef}
                className="topbar-range-selector__input"
                value={editingField === "to" && !editedFields.to ? "" : toValue}
                placeholder={editingField === "to" && !editedFields.to ? toValue || toPlaceholder : toPlaceholder}
                onMouseDown={() => {
                  beginEdit("to");
                  setIsOpen(true);
                }}
                onFocus={() => {
                  beginEdit("to");
                  setIsOpen(true);
                }}
                onClick={() => {
                  beginEdit("to");
                  setIsOpen(true);
                }}
                onChange={(event) => {
                  setEditedFields((current) => ({ ...current, to: true }));
                  onToChange(event.target.value);
                  setIsOpen(true);
                }}
                onBlur={() => {
                  if (editedFields.to && onCommit(true) !== false) closePanel();
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    if (!editedFields.to) {
                      finishFieldWithoutEdit("to");
                      commitUsingCurrentFromAsTo();
                      return;
                    }
                    const committed = onCommit(true);
                    if (committed !== false) {
                      closePanel();
                    }
                    return;
                  }
                  if (event.key === "Tab" && !event.shiftKey) {
                    event.preventDefault();
                    if (!editedFields.to) {
                      finishFieldWithoutEdit("to");
                      commitUsingCurrentFromAsTo();
                      return;
                    }
                    const committed = onCommit(true);
                    if (committed !== false) {
                      closePanel();
                    }
                    return;
                  }
                  if (event.key === "Escape") {
                    event.preventDefault();
                    dismissPanel();
                  }
                }}
                aria-label={`${toLabel} period`}
              />
            </label>
          </div>

          {isOpen ? (
            <div ref={quickSelectRef} className="topbar-range-selector__quick-select" role="dialog" aria-label="Quick period selection">
              <div className="topbar-range-selector__title">Quick Select</div>

              <div className="topbar-range-selector__row">
                <span className="topbar-range-selector__label">{monthLabel}</span>
                <button
                  type="button"
                  className="topbar-range-selector__nav"
                  onClick={onMonthBack}
                  disabled={disableMonthBack}
                  aria-label={`Show newer ${monthLabel.toLowerCase()}s`}
                >
                  {"<"}
                </button>
                <div className="topbar-range-selector__chips">
                  {monthChips.map((chip) => (
                    <button
                      key={chip.key}
                      type="button"
                      className={`topbar-range-selector__chip${chip.muted ? " topbar-range-selector__chip--muted" : ""}`}
                      onClick={() => {
                        chip.onSelect();
                        closePanel();
                      }}
                      aria-label={chip.ariaLabel ?? chip.label}
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="topbar-range-selector__nav"
                  onClick={onMonthForward}
                  disabled={disableMonthForward}
                  aria-label={`Show older ${monthLabel.toLowerCase()}s`}
                >
                  {">"}
                </button>
              </div>

              <div className="topbar-range-selector__row">
                <span className="topbar-range-selector__label">{yearLabel}</span>
                <button
                  type="button"
                  className="topbar-range-selector__nav"
                  onClick={onYearBack}
                  disabled={disableYearBack}
                  aria-label={`Show newer ${yearLabel.toLowerCase()}s`}
                >
                  {"<"}
                </button>
                <div className="topbar-range-selector__chips">
                  {yearChips.map((chip) => (
                    <button
                      key={chip.key}
                      type="button"
                      className={`topbar-range-selector__chip${chip.muted ? " topbar-range-selector__chip--muted" : ""}`}
                      onClick={() => {
                        chip.onSelect();
                        closePanel();
                      }}
                      aria-label={chip.ariaLabel ?? chip.label}
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="topbar-range-selector__nav"
                  onClick={onYearForward}
                  disabled={disableYearForward}
                  aria-label={`Show older ${yearLabel.toLowerCase()}s`}
                >
                  {">"}
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    ),
    [
      disableMonthBack,
      disableMonthForward,
      disableYearBack,
      disableYearForward,
      editedFields.from,
      editedFields.to,
      editingField,
      fromLabel,
      fromPlaceholder,
      fromValue,
      isOpen,
      monthChips,
      monthLabel,
      onCommit,
      onDismiss,
      onFromCommit,
      onFromChange,
      onMonthBack,
      onMonthForward,
      onToChange,
      onYearBack,
      onYearForward,
      toLabel,
      toPlaceholder,
      toValue,
      yearChips,
      yearLabel,
    ],
  );

  if (hostId) {
    if (!host) {
      return null;
    }
    return createPortal(content, host);
  }

  return content;
}
