import { Check, Copy } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent, type RefObject } from "react";
import type { EditClientFormValues } from "../records";

export function buildAllCredentialText(form: EditClientFormValues, displayName: string): string {
  return [
    `*${displayName}*`,
    buildSectionCredentialText(form, "gst", false),
    buildSectionCredentialText(form, "it", false),
    buildSectionCredentialText(form, "tds", false),
  ].filter(Boolean).join("\n\n");
}

type AddClientCredentialFieldsProps = {
  form: EditClientFormValues;
  gstinError: string;
  isEditMode: boolean;
  nameRef: RefObject<HTMLInputElement | null>;
  passwordRef: RefObject<HTMLInputElement | null>;
  updateField: (field: keyof EditClientFormValues) => (event: ChangeEvent<HTMLInputElement>) => void;
};

export function AddClientCredentialFields({
  form,
  gstinError,
  isEditMode,
  nameRef,
  passwordRef,
  updateField,
}: AddClientCredentialFieldsProps) {
  const [copiedSection, setCopiedSection] = useState<"it" | "tds" | "gst" | null>(null);
  const [copiedField, setCopiedField] = useState<keyof EditClientFormValues | null>(null);
  const copiedResetTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copiedResetTimerRef.current !== null) {
        window.clearTimeout(copiedResetTimerRef.current);
      }
    };
  }, []);

  async function copySection(section: "it" | "tds" | "gst") {
    const sectionText = buildSectionCredentialText(form, section);
    await copyText(sectionText);
    setCopiedSection(section);
    if (copiedResetTimerRef.current !== null) {
      window.clearTimeout(copiedResetTimerRef.current);
    }
    copiedResetTimerRef.current = window.setTimeout(() => setCopiedSection(null), 1200);
  }

  async function copyField(field: keyof EditClientFormValues) {
    const value = getFieldCopyValue(form, field);
    if (!value) {
      return;
    }
    await copyText(value);
    setCopiedField(field);
    if (copiedResetTimerRef.current !== null) {
      window.clearTimeout(copiedResetTimerRef.current);
    }
    copiedResetTimerRef.current = window.setTimeout(() => setCopiedField(null), 1200);
  }

  return (
    <>
      <label className="client-modal__field">
        <span>Name</span>
        <div className="client-modal__field-control">
          <input ref={nameRef} value={form.name} onChange={updateField("name")} placeholder="Client display name" />
          {isEditMode ? <FieldCopyButton copied={copiedField === "name"} label="Copy name" onClick={() => void copyField("name")} /> : null}
        </div>
      </label>

      <div className="client-modal__credential-grid">
        <section className="client-modal__credential-section" aria-label="GST credentials">
          <div className="client-modal__section-header">
            <p className="client-modal__section-title">GST</p>
          </div>
          <label className="client-modal__field">
            <span>Username</span>
            <div className="client-modal__field-control">
              <input value={form.username} onChange={updateField("username")} placeholder="GST portal username" />
              {isEditMode ? <FieldCopyButton copied={copiedField === "username"} label="Copy GST username" onClick={() => void copyField("username")} /> : null}
            </div>
          </label>
          <label className="client-modal__field">
            <span>Password</span>
            <div className="client-modal__field-control">
              <input
                ref={passwordRef}
                value={form.password}
                onChange={updateField("password")}
                type="text"
                placeholder={isEditMode ? "Keep current password" : "GST password"}
              />
              {isEditMode ? <FieldCopyButton copied={copiedField === "password"} label="Copy GST password" onClick={() => void copyField("password")} /> : null}
            </div>
          </label>
          <label className="client-modal__field">
            <span>GSTIN</span>
            <div className="client-modal__field-control">
              <input
                value={form.gstin}
                onChange={updateField("gstin")}
                placeholder="27ABCDE1234F1Z5"
                autoCapitalize="characters"
                autoCorrect="off"
                spellCheck={false}
                inputMode="text"
                maxLength={15}
                aria-invalid={gstinError ? true : undefined}
                aria-describedby={gstinError ? "add-client-gstin-error" : undefined}
              />
              {isEditMode ? <FieldCopyButton copied={copiedField === "gstin"} label="Copy GSTIN" onClick={() => void copyField("gstin")} /> : null}
            </div>
            {gstinError ? (
              <div id="add-client-gstin-error" className="client-modal__field-error">
                {gstinError}
              </div>
            ) : null}
          </label>
          <SectionCopyButton
            copied={copiedSection === "gst"}
            label="Copy GST credentials"
            onClick={() => void copySection("gst")}
          />
        </section>

        <section className="client-modal__credential-section" aria-label="Income Tax credentials">
          <div className="client-modal__section-header">
            <p className="client-modal__section-title">IT</p>
          </div>
          <label className="client-modal__field">
            <span>PAN / Username</span>
            <div className="client-modal__field-control">
              <input value={form.itLogin} onChange={updateField("itLogin")} placeholder="Income Tax PAN" />
              {isEditMode ? <FieldCopyButton copied={copiedField === "itLogin"} label="Copy PAN / Username" onClick={() => void copyField("itLogin")} /> : null}
            </div>
          </label>
          <label className="client-modal__field">
            <span>Password</span>
            <div className="client-modal__field-control">
              <input
                value={form.itPassword}
                onChange={updateField("itPassword")}
                type="text"
                placeholder="Income Tax password"
              />
              {isEditMode ? <FieldCopyButton copied={copiedField === "itPassword"} label="Copy IT password" onClick={() => void copyField("itPassword")} /> : null}
            </div>
          </label>
          <SectionCopyButton
            copied={copiedSection === "it"}
            label="Copy IT credentials"
            onClick={() => void copySection("it")}
          />
        </section>

        <section className="client-modal__credential-section" aria-label="TDS credentials">
          <div className="client-modal__section-header">
            <p className="client-modal__section-title">TDS</p>
          </div>
          <label className="client-modal__field">
            <span>TAN / Username</span>
            <div className="client-modal__field-control">
              <input value={form.itTdsLogin} onChange={updateField("itTdsLogin")} placeholder="TDS TAN" />
              {isEditMode ? <FieldCopyButton copied={copiedField === "itTdsLogin"} label="Copy TAN / Username" onClick={() => void copyField("itTdsLogin")} /> : null}
            </div>
          </label>
          <label className="client-modal__field">
            <span>Password</span>
            <div className="client-modal__field-control">
              <input
                value={form.itTdsPassword}
                onChange={updateField("itTdsPassword")}
                type="text"
                placeholder="TDS password"
              />
              {isEditMode ? <FieldCopyButton copied={copiedField === "itTdsPassword"} label="Copy TDS password" onClick={() => void copyField("itTdsPassword")} /> : null}
            </div>
          </label>
          <SectionCopyButton
            copied={copiedSection === "tds"}
            label="Copy TDS credentials"
            onClick={() => void copySection("tds")}
          />
        </section>
      </div>
    </>
  );
}

function SectionCopyButton({
  copied,
  label,
  onClick,
}: {
  copied: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      className={`client-modal__section-copy ${copied ? "client-modal__section-copy--copied" : ""}`}
      type="button"
      aria-label={copied ? "Copied" : label}
      title={copied ? "Copied" : label}
      onClick={onClick}
    >
      {copied ? <Check size={14} /> : <Copy size={14} />}
    </button>
  );
}

function FieldCopyButton({
  copied,
  label,
  onClick,
}: {
  copied: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      className={`client-modal__field-copy ${copied ? "client-modal__field-copy--copied" : ""}`}
      type="button"
      aria-label={copied ? "Copied" : label}
      title={copied ? "Copied" : label}
      onClick={onClick}
    >
      {copied ? <Check size={13} /> : <Copy size={13} />}
    </button>
  );
}

async function copyText(value: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(value);
    return;
  }
  const textarea = document.createElement("textarea");
  textarea.value = value;
  textarea.setAttribute("readonly", "true");
  textarea.style.position = "fixed";
  textarea.style.left = "-9999px";
  document.body.appendChild(textarea);
  textarea.select();
  const copied = document.execCommand("copy");
  document.body.removeChild(textarea);
  if (!copied) {
    throw new Error("Clipboard copy failed.");
  }
}

function getFieldCopyValue(form: EditClientFormValues, field: keyof EditClientFormValues): string {
  const value = String(form[field] ?? "").trim();
  if (field === "gstin") {
    return value.toUpperCase();
  }
  return value;
}

function buildSectionCredentialText(form: EditClientFormValues, section: "it" | "tds" | "gst", includeName = true): string {
  const name = form.name.trim() || "Client";
  if (section === "it") {
    const lines = [`*IT credentials*`, form.itLogin.trim() ? `PAN / Username: ${form.itLogin.trim()}` : "", form.itPassword ? `Password: ${form.itPassword}` : ""].filter(Boolean);
    return lines.length > 1 ? [...(includeName ? [`Name: ${name}`] : []), ...lines].join("\n") : "";
  }
  if (section === "tds") {
    const lines = [`*TDS credentials*`, form.itTdsLogin.trim() ? `TAN / Username: ${form.itTdsLogin.trim()}` : "", form.itTdsPassword ? `Password: ${form.itTdsPassword}` : ""].filter(Boolean);
    return lines.length > 1 ? [...(includeName ? [`Name: ${name}`] : []), ...lines].join("\n") : "";
  }
  const lines = [
    `*GST credentials*`,
    form.username.trim() ? `Username: ${form.username.trim()}` : "",
    form.password ? `Password: ${form.password}` : "",
    form.gstin.trim() ? `GSTIN: ${form.gstin.trim().toUpperCase()}` : "",
  ].filter(Boolean);
  return lines.length > 1 ? [...(includeName ? [`Name: ${name}`] : []), ...lines].join("\n") : "";
}
