import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";
import { isScopedRemote } from "../../../api/runtimeMode";
import type { ClientRecord } from "../records";
import type { IncomeTaxCredentialKind } from "../incomeTaxApi";

type Props = {
  client: ClientRecord; connecting: boolean; incomeTaxLoginKey: string | null;
  incomeTaxCredentialClass: string; tdsCredentialClass: string; gstCredentialClass: string;
  onEditClient: (client: ClientRecord) => void;
  onOpenIncomeTaxClient: (client: ClientRecord, startLogin?: boolean) => void;
  onIncomeTaxLogin: (client: ClientRecord, kind: IncomeTaxCredentialKind) => void;
  onLoginClient: (client: ClientRecord) => void;
};

/** Scoped remote hides credential management; full development exposes the existing controls. */
export function ClientSelectionActions(props: Props) {
  const { client } = props;
  return <span className="client-row-card__actions">
    {!isScopedRemote() ? <>
      <button className="client-row-card__action" type="button" aria-label={`Edit ${client.displayName}`} onClick={(event) => { event.stopPropagation(); props.onEditClient(client); }}><WorkspaceIcon name="edit" /></button>
      <button className={`client-row-card__action ${props.incomeTaxCredentialClass}`} type="button" aria-label={`Income Tax login for ${client.displayName}`} title={client.hasIncomeTaxCredentials ? "Income Tax Login" : "Income Tax Login - credentials missing"} disabled={props.incomeTaxLoginKey === `${client.username}:income_tax`} onClick={(event) => { event.stopPropagation(); props.onOpenIncomeTaxClient(client, true); }}><span aria-hidden="true">IT</span></button>
      <button className={`client-row-card__action client-row-card__action--text ${props.tdsCredentialClass}`} type="button" aria-label={`Income Tax TDS login for ${client.displayName}`} title={client.hasTdsCredentials ? "Income Tax TDS Login" : "Income Tax TDS Login - credentials missing"} disabled={props.incomeTaxLoginKey === `${client.username}:tds`} onClick={(event) => { event.stopPropagation(); props.onIncomeTaxLogin(client, "tds"); }}><span aria-hidden="true">TDS</span></button>
    </> : null}
    <button className={`client-row-card__action ${props.gstCredentialClass}`} type="button" aria-label={`Login ${client.displayName}`} title={client.hasPassword ? "GST Login" : "GST Login - credentials missing"} disabled={props.connecting} onClick={(event) => { event.stopPropagation(); props.onLoginClient(client); }}><span aria-hidden="true">G</span></button>
  </span>;
}
