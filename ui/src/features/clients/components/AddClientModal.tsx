import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";
import { ModalEntrance } from "../../../shared/components/ModalEntrance";
import { useModalAccessibility } from "../../../shared/hooks/useModalAccessibility";
import { revealClientPasswords } from "../api";
import type { ClientRecord, EditClientFormValues, NewClientFormValues } from "../records";
import { buildAllCredentialText } from "./AddClientCredentialFields";
import { ClientCredentialFormView } from "./ClientCredentialFormView";
import { ClientProfileView } from "./ClientProfileView";
import { ClientSegmentPicker } from "./ClientSegmentPicker";

type AddClientModalProps = {
  onClose: () => void;
  mode?: "create" | "edit";
  initialClient?: ClientRecord | null;
  autoFocusPassword?: boolean;
  onSaveNew?: (values: NewClientFormValues) => Promise<void>;
  onSaveEdit?: (values: EditClientFormValues, clientId: string) => Promise<void>;
  onLoginEdit?: (values: EditClientFormValues, clientId: string) => Promise<void>;
  smootherTransitions?: boolean;
};

const emptyForm: NewClientFormValues = {
  username: "", password: "", gstin: "", name: "",
  itLogin: "", itPassword: "", itTdsLogin: "", itTdsPassword: "",
  segments: [],
};

const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const CLIENT_MODAL_PULSE_ENABLED = false;
const CLIENT_PROFILE_ENTRANCE_DURATION_MS = 800;
const CLIENT_PROFILE_EXIT_DURATION_MS = 90;

function hasCompleteGstCredentials(form: EditClientFormValues): boolean {
  return Boolean(form.username.trim() && form.password && form.gstin.trim());
}

function hasCompleteIncomeTaxCredentials(form: EditClientFormValues): boolean {
  return Boolean(form.itLogin.trim() && form.itPassword);
}

function hasCompleteTdsCredentials(form: EditClientFormValues): boolean {
  return Boolean(form.itTdsLogin.trim() && form.itTdsPassword);
}

function validateClientForm(form: EditClientFormValues, mode: "save" | "login", gstinError: string): string {
  if (!form.name.trim()) {
    return "Name is required.";
  }
  if (gstinError) {
    return gstinError;
  }
  if (mode === "login") {
    if (!hasCompleteGstCredentials(form)) {
      return "GST username, password, and GSTIN are required for GST login.";
    }
    return "";
  }
  if (hasCompleteGstCredentials(form) || hasCompleteIncomeTaxCredentials(form) || hasCompleteTdsCredentials(form)) {
    return "";
  }
  return "Enter credentials for at least one section: GST, IT, or TDS.";
}

export function AddClientModal({
  onClose,
  mode = "create",
  initialClient = null,
  autoFocusPassword = false,
  onSaveNew,
  onSaveEdit,
  onLoginEdit,
  smootherTransitions = true,
}: AddClientModalProps) {
  const [form, setForm] = useState<EditClientFormValues>(() =>
    mode === "edit" && initialClient
      ? {
          username: initialClient.gstUsername,
          password: "",
          gstin: initialClient.gstin,
          name: initialClient.name,
          itLogin: initialClient.itLogin,
          itPassword: "",
          itTdsLogin: initialClient.itTdsLogin,
          itTdsPassword: "",
          segments: initialClient.segments,
        }
      : emptyForm,
  );
  const [error, setError] = useState("");
  const [gstinValidationRequested, setGstinValidationRequested] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isCopied, setIsCopied] = useState(false);
  const [isClosing, setIsClosing] = useState(false);
  const [transitionsEnabled] = useState(smootherTransitions);
  const [view, setView] = useState<"edit" | "profile" | "history">("edit");
  const nameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const copiedResetTimerRef = useRef<number | null>(null);
  const closeTimerRef = useRef<number | null>(null);
  const initialPasswordsRef = useRef({ GST: "", IT: "", TDS: "" });
  const initialFormRef = useRef<EditClientFormValues>(form);
  const isEditMode = mode === "edit";

  const isDirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(initialFormRef.current), [form]);

  const requestClose = useCallback(() => {
    if (isDirty && !window.confirm("Discard unsaved client edits?")) return;
    if (!transitionsEnabled || isClosing) {
      if (!isClosing) onClose();
      return;
    }
    setIsClosing(true);
    closeTimerRef.current = window.setTimeout(onClose, CLIENT_PROFILE_EXIT_DURATION_MS);
  }, [isClosing, isDirty, onClose, transitionsEnabled]);

  const modalRef = useModalAccessibility<HTMLDivElement>({ onClose: requestClose });

  useEffect(() => {
    if (view === "edit") return;
    const handle = window.requestAnimationFrame(() => modalRef.current?.querySelector<HTMLButtonElement>(".client-profile__back")?.focus());
    return () => window.cancelAnimationFrame(handle);
  }, [modalRef, view]);

  useEffect(() => {
    if (isEditMode) {
      return;
    }
    const focusTimer = window.setTimeout(() => nameRef.current?.focus(), 0);
    return () => window.clearTimeout(focusTimer);
  }, [isEditMode]);

  useEffect(() => {
    if (autoFocusPassword && passwordRef.current) {
      passwordRef.current.focus();
    }
  }, [autoFocusPassword]);

  useEffect(() => {
    if (!isEditMode || !initialClient) {
      return;
    }
    let active = true;
    void revealClientPasswords(initialClient)
      .then((revealed) => {
        if (!active) return;
        initialPasswordsRef.current = { GST: revealed.password, IT: revealed.itPassword, TDS: revealed.itTdsPassword };
        initialFormRef.current = revealed;
        setForm(revealed);
      })
      .catch((revealError) => {
        if (active) setError(revealError instanceof Error ? revealError.message : "Saved passwords could not be loaded.");
      });
    return () => {
      active = false;
      initialPasswordsRef.current = { GST: "", IT: "", TDS: "" };
      if (copiedResetTimerRef.current !== null) {
        window.clearTimeout(copiedResetTimerRef.current);
      }
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, [initialClient, isEditMode]);

  const updateField =
    (field: keyof EditClientFormValues) =>
    (event: ChangeEvent<HTMLInputElement>) => {
      const nextValue =
        field === "gstin" ? event.target.value.toUpperCase().replace(/\s+/g, "") : event.target.value;
      setForm((current) => ({ ...current, [field]: nextValue }));
    };

  const gstinError = useMemo(() => {
    const value = form.gstin.trim();
    if (!value) {
      return "";
    }
    if (GSTIN_PATTERN.test(value)) {
      return "";
    }
    return "Enter a valid 15-character GSTIN such as 27ABCDE1234F1Z5.";
  }, [form.gstin]);

  const clientDisplayName = useMemo(() => {
    return (form.name.trim() || initialClient?.name?.trim() || form.username.trim() || "Client").trim();
  }, [form.name, form.username, initialClient?.name]);

  const clientGstin = useMemo(() => {
    return (form.gstin.trim().toUpperCase() || initialClient?.gstin?.trim().toUpperCase() || "").trim();
  }, [form.gstin, initialClient?.gstin]);

  const credentialText = useMemo(() => {
    return buildAllCredentialText(form, clientDisplayName);
  }, [clientDisplayName, form]);

  async function copyCredentials() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(credentialText);
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = credentialText;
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
      setIsCopied(true);
      if (copiedResetTimerRef.current !== null) {
        window.clearTimeout(copiedResetTimerRef.current);
      }
      copiedResetTimerRef.current = window.setTimeout(() => {
        setIsCopied(false);
        copiedResetTimerRef.current = null;
      }, 1200);
    } catch (copyError) {
      setError(copyError instanceof Error ? copyError.message : "Clipboard copy failed.");
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isEditMode) {
      await submitNewClient();
    }
  }

  async function submitNewClient() {
    setError("");
    setGstinValidationRequested(true);
    const validationError = validateClientForm(form, "save", gstinError);
    if (validationError) {
      setError(validationError);
      return;
    }
    if (!onSaveNew) {
      setError("Save is not available right now.");
      return;
    }
    setIsSubmitting(true);
    try {
      const values: NewClientFormValues = {
        username: form.username.trim(),
        password: form.password === initialPasswordsRef.current.GST ? "" : form.password,
        gstin: form.gstin.trim().toUpperCase(),
        name: form.name.trim(),
        itLogin: form.itLogin.trim(),
        itPassword: form.itPassword === initialPasswordsRef.current.IT ? "" : form.itPassword,
        itTdsLogin: form.itTdsLogin.trim(),
        itTdsPassword: form.itTdsPassword === initialPasswordsRef.current.TDS ? "" : form.itTdsPassword,
        segments: form.segments,
      };
      await onSaveNew(values);
    } catch (submitError) {
      const fallbackMessage = "Client save failed. Please try again.";
      const message = submitError instanceof Error ? submitError.message : fallbackMessage;
      setError(message);
      setIsSubmitting(false);
    }
  }

  async function submitEdit(mode: "save" | "login") {
    setError("");
    setGstinValidationRequested(true);
    const validationError = validateClientForm(form, mode, gstinError);
    if (validationError) {
      setError(validationError);
      return;
    }
    if (!initialClient) {
      setError("Edit mode is not available right now.");
      return;
    }
    setIsSubmitting(true);
    try {
      const values: EditClientFormValues = {
        username: form.username.trim(),
        password: form.password,
        gstin: form.gstin.trim().toUpperCase(),
        name: form.name.trim(),
        itLogin: form.itLogin.trim(),
        itPassword: form.itPassword,
        itTdsLogin: form.itTdsLogin.trim(),
        itTdsPassword: form.itTdsPassword,
        segments: form.segments,
      };
      if (mode === "login") {
        if (!onLoginEdit) {
          throw new Error("Login is not available right now.");
        }
        await onLoginEdit(values, initialClient.clientId);
      } else {
        if (!onSaveEdit) {
          throw new Error("Save is not available right now.");
        }
        await onSaveEdit(values, initialClient.clientId);
      }
    } catch (submitError) {
      const fallbackMessage =
        mode === "login" ? "Client login failed. Please try again." : "Client update failed. Please try again.";
      const message = submitError instanceof Error ? submitError.message : fallbackMessage;
      setError(message);
      setIsSubmitting(false);
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) requestClose(); }}>
      <ModalEntrance
        ref={modalRef}
        className={`client-modal glass-panel ${view !== "edit" ? "client-modal--profile" : ""}`}
        enabled={transitionsEnabled}
        isClosing={isClosing}
        pulseEnabled={CLIENT_MODAL_PULSE_ENABLED}
        entranceDurationMs={CLIENT_PROFILE_ENTRANCE_DURATION_MS}
        exitDurationMs={CLIENT_PROFILE_EXIT_DURATION_MS}
        role="dialog"
        aria-modal="true"
        aria-label={view === "history" ? "Client profile history" : view === "profile" ? "Client profile" : isEditMode ? "Edit client" : "New client"}
        tabIndex={-1}
      >
        <div className="glass-panel__shine" />

        <div className="client-modal__header">
          <div className={view !== "edit" ? "client-profile__header-title" : undefined}>
            {view !== "edit" ? <button className="client-profile__back" type="button" onClick={() => setView(view === "history" ? "profile" : "edit")} aria-label={view === "history" ? "Back to client profile" : "Back to edit client"}><WorkspaceIcon name="arrow_back" /></button> : null}
            <p className="client-modal__eyebrow">{view === "history" ? "Profile history" : view === "profile" ? <>Client profile <span className="client-profile__beta">Beta</span></> : isEditMode ? "Edit client" : "New client"}</p>
          </div>
          {view === "edit" ? <ClientSegmentPicker
            disabled={isSubmitting}
            selected={form.segments}
            onChange={(segments) => setForm((current) => ({ ...current, segments }))}
          /> : null}
          <button className="icon-button" type="button" aria-label="Close add client" onClick={requestClose}>
            <WorkspaceIcon name="close" />
          </button>
        </div>

        {view === "edit" ? <ClientCredentialFormView form={form} gstinError={gstinValidationRequested ? gstinError : ""} isEditMode={isEditMode} isSubmitting={isSubmitting} error={error} copied={isCopied} nameRef={nameRef} passwordRef={passwordRef} onSubmit={handleSubmit} updateField={updateField} onCopy={() => void copyCredentials()} onProfile={initialClient ? () => setView("profile") : undefined} onSaveEdit={() => void submitEdit("save")} /> : initialClient ? <ClientProfileView client={initialClient} view={view} onHistory={() => setView("history")} onBack={() => setView("profile")} /> : null}
      </ModalEntrance>
    </div>
  );
}
