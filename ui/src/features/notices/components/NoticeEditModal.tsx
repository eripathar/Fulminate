import { X } from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { getNoticeBaseValues, getNoticeEditValues, getNoticeEffectiveValues, NOTICE_EDIT_FIELDS } from "../noticeEffectiveState";
import { followUpStatus, primaryStatus, statusTone } from "../noticeStatus";
import type { CanonicalNoticeField, EditableNoticeField, NoticeOverrides, NoticeView } from "../records";
import { NoticeCalendarAction } from "./NoticeCalendarAction";

const LAST_EDITOR_KEY = "gst:notices:last-editor";
const STATUS_OPTIONS: Array<[string, string]> = [
  ["auto_due", "Auto"], ["responded", "Responded"], ["drop_order_received", "Drop order rec'd"],
  ["demand_order_received", "Demand order rec'd"], ["just_fyi", "Just FYI"], ["custom", "Custom"],
];
const FOLLOW_UP_OPTIONS: Array<[string, string]> = [["none", "None"], ["appeal", "Appeal"], ["payment", "Payment"], ["hearing", "Hearing"], ["custom", "Custom"]];
const DATE_FIELDS = new Set<CanonicalNoticeField>(["follow_up_due_date"]);

function selectedOptionClass(selected: boolean, tone: "danger" | "warning" | "success" | "neutral" | "follow-up"): string {
  return selected ? `notice-option notice-option--selected notice-option--${tone}` : "notice-option";
}

function dateInputValue(value: string): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const isoMatch = /^(\d{4})[\/-](\d{2})[\/-](\d{2})$/.exec(value);
  if (isoMatch) return `${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]}`;
  const localMatch = /^(\d{2})[\/-](\d{2})[\/-](\d{4})$/.exec(value);
  return localMatch ? `${localMatch[3]}-${localMatch[2]}-${localMatch[1]}` : "";
}

export function NoticeEditModal(props: {
  notice: NoticeView;
  clientName?: string;
  overrides: NoticeOverrides | undefined;
  saving: boolean;
  error: string;
  conflict: boolean;
  reloadVersion: number;
  onReload: () => void;
  onClose: () => void;
  onHistory: () => void;
  onSave: (args: {
    editedBy: string;
    baseValues: Record<EditableNoticeField, string>;
    expectedValues: Record<EditableNoticeField, string>;
    updates: Partial<Record<EditableNoticeField, string>>;
  }) => void;
}) {
  const modalRef = useModalAccessibility<HTMLElement>({ onClose: props.onClose, closeOnEscape: !props.saving });
  const baseValues = useMemo(() => getNoticeBaseValues(props.notice), [props.notice]);
  const expectedValues = useMemo(() => getNoticeEffectiveValues(props.notice, props.overrides), [props.notice, props.overrides]);
  const initial = useMemo(() => getNoticeEditValues(props.notice, props.overrides), [props.notice, props.overrides]);
  const [values, setValues] = useState(initial);
  const [editedBy, setEditedBy] = useState(() => localStorage.getItem(LAST_EDITOR_KEY) ?? "");
  const [validationError, setValidationError] = useState("");
  const saveHintId = useId();
  useEffect(() => { setValues(initial); setValidationError(""); }, [initial, props.reloadVersion]);
  const updates = Object.fromEntries(NOTICE_EDIT_FIELDS.map((field): [CanonicalNoticeField, string] => [field, DATE_FIELDS.has(field) ? dateInputValue(values[field]) || values[field] : values[field]]).filter(([field, value]) => value !== initial[field])) as Partial<Record<EditableNoticeField, string>>;
  const editorMissing = !editedBy.trim();
  const hasChanges = Object.keys(updates).length > 0;
  const canSave = !editorMissing && hasChanges && !props.saving;
  const showEditorHint = hasChanges && editorMissing && !props.saving;
  const followUpPreview = followUpStatus(values);
  const dueDate = dateInputValue(values.due_date);
  const followUpDisabled = values.follow_up_type === "none";
  const followUpDate = dateInputValue(values.follow_up_due_date);
  const dueUnsaved = Boolean(dueDate && dueDate !== dateInputValue(initial.due_date));
  const followUpUnsaved = Boolean(!followUpDisabled && followUpDate && followUpDate !== dateInputValue(initial.follow_up_due_date));
  const calendarNoticeKey = props.notice.identityKind === "portal_id" ? props.notice.noticeKey : undefined;
  const update = (field: CanonicalNoticeField, value: string) => setValues((current) => ({ ...current, [field]: value }));
  const save = () => {
    if (values.status_mode === "custom" && !values.custom_status.trim()) return setValidationError("Custom status is required.");
    if (values.follow_up_type === "custom" && !values.follow_up_custom_text.trim()) return setValidationError("Custom follow-up is required.");
    setValidationError("");
    localStorage.setItem(LAST_EDITOR_KEY, editedBy.trim());
    props.onSave({ editedBy: editedBy.trim(), baseValues, expectedValues, updates });
  };

  return (
    <div className="client-modal-backdrop notice-edit-modal-backdrop" onMouseDown={(event) => !props.saving && event.target === event.currentTarget && props.onClose()}>
      <section ref={modalRef} className="notice-edit-modal glass-panel" role="dialog" aria-modal="true" aria-label="Edit Notice" tabIndex={-1}>
        <div className="glass-panel__shine" />
        <header className="notice-edit-modal__header">
          <div><p>Edit Notice</p>{props.notice.portalNoticeId ? <h2>Notice / Order ID: {props.notice.portalNoticeId}</h2> : null}</div>
          <div>
            <button className="ghost-button" type="button" onClick={props.onHistory}>History</button>
            <button className="icon-button" type="button" aria-label="Close edit notice" onClick={props.onClose} disabled={props.saving}><X size={18} /></button>
          </div>
        </header>

        <div className="notice-edit-modal__body">
          <div className="notice-edit-modal__top-grid">
            <label><span>Type</span><input list="notice-type-options" value={values.notice_type} maxLength={40} onChange={(event) => update("notice_type", event.target.value)} /></label>
            <label><span>Period</span><input value={values.period} maxLength={12} onChange={(event) => update("period", event.target.value)} /></label>
            <label><span>Issue Date</span><input type="date" value={dateInputValue(values.issue_date)} onChange={(event) => update("issue_date", event.target.value)} /></label>
            <div className="notice-calendar-field">
              <label>
                <span className="notice-edit-modal__date-caption">Due Date <small className="notice-edit-modal__date-unsaved" aria-hidden={!dueUnsaved}>Unsaved</small></span>
                <input type="date" value={dueDate} onChange={(event) => update("due_date", event.target.value)} />
              </label>
              <NoticeCalendarAction key={dueDate} date={dueDate} deadline="due" noticeKey={calendarNoticeKey}
                clientName={props.clientName} details={values} unsaved={dueUnsaved} showWhenUnavailable />
            </div>
          </div>
          <datalist id="notice-type-options"><option value={props.notice.baseNoticeType} /></datalist>

          <label className="notice-edit-modal__full">
            <span>Notice / Order Description</span>
            <input value={values.description} maxLength={100} onChange={(event) => update("description", event.target.value)} />
            <small className="notice-edit-modal__counter notice-edit-modal__counter--input">{values.description.length} / 100</small>
          </label>

          <section className="notice-edit-modal__section" aria-labelledby="notice-status-label">
            <div className="notice-edit-modal__status-grid">
              <div>
                <div className="notice-edit-modal__status-heading">
                  <span id="notice-status-label" className="notice-edit-modal__label">Status</span>
                  <p className="notice-edit-modal__preview">Preview: <strong>{primaryStatus(values)}</strong></p>
                </div>
                <div className="notice-edit-modal__options">
                  {STATUS_OPTIONS.map(([value, label]) => (
                    <button
                      key={value}
                      className={selectedOptionClass(values.status_mode === value, value === "demand_order_received" ? "danger" : value === "responded" || value === "drop_order_received" ? "success" : value === "auto_due" ? statusTone("auto_due", values.due_date) : "neutral")}
                      type="button"
                      onClick={() => update("status_mode", value)}
                    >
                      {label}
                    </button>
                  ))}
                  <label className="notice-edit-modal__custom-status" aria-label="Custom status">
                    <input value={values.custom_status} maxLength={30} onChange={(event) => { update("custom_status", event.target.value); update("status_mode", "custom"); }} placeholder="Custom status" />
                    <small className="notice-edit-modal__counter notice-edit-modal__counter--input">{values.custom_status.length} / 30</small>
                  </label>
                </div>
              </div>
            </div>
          </section>

          <section className="notice-edit-modal__section" aria-labelledby="notice-follow-up-label">
            <div className="notice-edit-modal__follow-grid">
              <div className="notice-edit-modal__status-heading">
                <span id="notice-follow-up-label" className="notice-edit-modal__label">Follow-up</span>
                <p className="notice-edit-modal__preview notice-edit-modal__follow-preview">
                  {followUpPreview && <span title={followUpPreview.label}>Preview: <strong>{followUpPreview.label}</strong></span>}
                  <small className="notice-edit-modal__date-unsaved" aria-hidden={!followUpUnsaved}>Unsaved</small>
                </p>
              </div>
              <div className="notice-edit-modal__options">
                {FOLLOW_UP_OPTIONS.map(([value, label]) => (
                  <button
                    key={value}
                    className={selectedOptionClass(values.follow_up_type === value, value === "none" ? "neutral" : "follow-up")}
                    type="button"
                    onClick={() => { update("follow_up_type", value); if (value === "none") update("follow_up_due_date", ""); }}
                  >
                    {label}
                  </button>
                ))}
                <label className="notice-edit-modal__custom-status notice-edit-modal__custom-follow-up" aria-label="Custom follow-up">
                  <input value={values.follow_up_custom_text} maxLength={24} onChange={(event) => { update("follow_up_custom_text", event.target.value); update("follow_up_type", "custom"); }} placeholder="Custom follow-up" />
                  <small className="notice-edit-modal__counter notice-edit-modal__counter--input">{values.follow_up_custom_text.length} / 24</small>
                </label>
                <div className="notice-edit-modal__follow-due notice-calendar-field">
                  <label aria-label="Follow-up due date">
                    <span>Due</span>
                    <input type="date" value={followUpDate} disabled={followUpDisabled} onChange={(event) => update("follow_up_due_date", event.target.value)} />
                  </label>
                  <NoticeCalendarAction key={followUpDate} date={followUpDisabled ? "" : followUpDate} deadline="follow-up" noticeKey={calendarNoticeKey}
                    clientName={props.clientName} details={values} followUpType={values.follow_up_type} unsaved={followUpUnsaved} showWhenUnavailable />
                </div>
              </div>
            </div>
          </section>

          <div className="notice-edit-modal__bottom-grid">
            <label><span>Assigned To</span><input list="notice-assignee-options" value={values.assigned_to} maxLength={40} onChange={(event) => update("assigned_to", event.target.value)} /></label>
            <label><span>Notes / Comments</span><textarea rows={2} maxLength={1000} value={values.notes} onChange={(event) => update("notes", event.target.value)} /><small className="notice-edit-modal__counter notice-edit-modal__counter--textarea">{values.notes.length} / 1000</small></label>
          </div>
          <datalist id="notice-assignee-options">{values.assigned_to ? <option value={values.assigned_to} /> : null}</datalist>
          {validationError || props.error ? <div className="client-modal__error">{validationError || props.error}{props.conflict ? <button className="ghost-button" type="button" onClick={props.onReload}>Reload Values</button> : null}</div> : null}
        </div>

        <footer data-editor-missing={showEditorHint || undefined}>
          <label className="notice-edit-modal__editor">
            <span>Edited by *</span>
            <input
              value={editedBy}
              maxLength={40}
              required
              aria-describedby={showEditorHint ? saveHintId : undefined}
              onChange={(event) => setEditedBy(event.target.value)}
            />
          </label>
          <div className="notice-edit-modal__actions">
            <small id={saveHintId} className="notice-edit-modal__save-hint" role="status">
              {showEditorHint && "Enter your name to save changes."}
            </small>
            <button className="ghost-button" type="button" onClick={props.onClose} disabled={props.saving}>Cancel</button>
            <button className="pill-button" type="button" disabled={!canSave} onClick={save}>{props.saving ? "Saving..." : "Save"}</button>
          </div>
        </footer>
      </section>
    </div>
  );
}
