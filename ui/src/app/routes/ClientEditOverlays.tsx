import { AddClientModal } from "../../features/clients/components/AddClientModal";
import { isPasswordExpiredWorkflow } from "./PortalWorkflowOverlays";

type ClientEditOverlaysProps = {
  workspace: any;
  portal: any;
  smootherTransitions: boolean;
};

export function ClientEditOverlays({ workspace, portal, smootherTransitions }: ClientEditOverlaysProps) {
  const wrongPasswordModal = portal.workflowModal.kind === "wrong_password" ? portal.workflowModal : null;
  const passwordExpiredModal = isPasswordExpiredWorkflow(portal.workflowModal) ? portal.workflowModal : null;
  const portalEdit = wrongPasswordModal || passwordExpiredModal;
  const selected = workspace.selectedClient;
  const portalEditClient = portalEdit?.clientId && selected?.clientId === portalEdit.clientId
    && selected.sessionId === portalEdit.sessionId ? selected : null;

  return (
    <>
      {workspace.clientModalState ? (
        <AddClientModal
          mode={workspace.clientModalState.mode}
          initialClient={workspace.clientModalState.mode === "edit" ? workspace.clientModalState.client : null}
          onClose={() => workspace.setClientModalState(null)}
          onSaveNew={workspace.handleSaveNewClient}
          onLoginEdit={workspace.handleLoginClientEdit}
          onSaveEdit={workspace.handleSaveClientEdit}
          smootherTransitions={smootherTransitions}
        />
      ) : null}
      {workspace.wrongPasswordPendingClient ? (
        <AddClientModal
          mode="edit"
          autoFocusPassword
          initialClient={workspace.wrongPasswordPendingClient}
          onClose={() => {
            workspace.setWrongPasswordPendingClient(null);
            workspace.setWrongPasswordIsNewClient(false);
          }}
          onLoginEdit={async (values, clientId) => {
            if (!values.password.trim()) {
              throw new Error("Enter the new password to continue.");
            }
            if (workspace.wrongPasswordIsNewClient) {
              await workspace.handleAddClientLogin({
                username: values.username,
                password: values.password,
                gstin: values.gstin,
                name: values.name,
                itLogin: values.itLogin,
                itPassword: values.itPassword,
                itTdsLogin: values.itTdsLogin,
                itTdsPassword: values.itTdsPassword,
              });
            } else {
              await workspace.handleLoginClientEdit(values, clientId);
            }
            workspace.setWrongPasswordPendingClient(null);
            workspace.setWrongPasswordIsNewClient(false);
          }}
          onSaveEdit={async (values, clientId) => {
            if (workspace.wrongPasswordIsNewClient) {
              await workspace.handleSaveNewClient({
                username: values.username,
                password: values.password,
                gstin: values.gstin,
                name: values.name,
                itLogin: values.itLogin,
                itPassword: values.itPassword,
                itTdsLogin: values.itTdsLogin,
                itTdsPassword: values.itTdsPassword,
              });
            } else {
              await workspace.handleSaveClientEdit(values, clientId);
            }
            workspace.setWrongPasswordPendingClient(null);
            workspace.setWrongPasswordIsNewClient(false);
          }}
          smootherTransitions={smootherTransitions}
        />
      ) : null}
      {(wrongPasswordModal || passwordExpiredModal) && portalEditClient ? (
        <AddClientModal
          key={`${portalEdit.clientId}:${portalEdit.sessionId}`}
          mode="edit"
          autoFocusPassword
          initialClient={portalEditClient}
          onClose={() => portal.dismissWorkflowModal()}
          onLoginEdit={async (values, clientId) => {
            if (!values.password.trim()) {
              throw new Error("Enter the new password to continue.");
            }
            if (passwordExpiredModal) {
              await workspace.handlePasswordExpiredSave(values, clientId);
              portal.dismissWorkflowModal();
              return;
            }
            await portal.submitWrongPasswordRetry(values.password);
          }}
          onSaveEdit={async (values, clientId) => {
            await workspace.handleSaveClientEdit(values, clientId);
            portal.dismissWorkflowModal();
          }}
          smootherTransitions={smootherTransitions}
        />
      ) : null}
    </>
  );
}
