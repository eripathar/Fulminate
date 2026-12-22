import type { ChangeEvent, FormEvent, RefObject } from "react";
import { AddClientCredentialFields } from "./AddClientCredentialFields";
import { ClientModalActions } from "./ClientModalActions";
import type { EditClientFormValues } from "../records";

type ClientCredentialFormViewProps = {
  form: EditClientFormValues;
  gstinError: string;
  isEditMode: boolean;
  isSubmitting: boolean;
  error: string;
  copied: boolean;
  nameRef: RefObject<HTMLInputElement | null>;
  passwordRef: RefObject<HTMLInputElement | null>;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  updateField: (field: keyof EditClientFormValues) => (event: ChangeEvent<HTMLInputElement>) => void;
  onCopy: () => void;
  onProfile?: () => void;
  onSaveEdit: () => void;
};

export function ClientCredentialFormView(props: ClientCredentialFormViewProps) {
  return <form className="client-modal__form" onSubmit={props.onSubmit}>
    <div className="client-modal__form-content">
      <AddClientCredentialFields form={props.form} gstinError={props.gstinError} isEditMode={props.isEditMode} nameRef={props.nameRef} passwordRef={props.passwordRef} updateField={props.updateField} />
      {props.error ? <div className="client-modal__error">{props.error}</div> : null}
    </div>
    <div className="client-modal__footer">
      <ClientModalActions copied={props.copied} disabled={props.isSubmitting} onCopy={props.onCopy} onProfile={props.onProfile} />
      <div className="client-modal__footer-actions client-modal__footer-actions--right">
        {props.isEditMode ? <button className="ghost-button" type="button" onClick={props.onSaveEdit} disabled={props.isSubmitting}>{props.isSubmitting ? "Saving..." : "Save"}</button> : <button className="pill-button" type="submit" disabled={props.isSubmitting}>{props.isSubmitting ? "Saving..." : "Save client"}</button>}
      </div>
    </div>
  </form>;
}
