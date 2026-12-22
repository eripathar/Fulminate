import { PortalWorkflowModal } from "../../features/clients/components/PortalWorkflowModal";

type PortalWorkflowOverlaysProps = {
  portal: any;
  incomeTaxLogin: any;
  onClosePortalWorkflow: () => void;
};

export function isPasswordExpiredWorkflow(workflowModal: any): boolean {
  return workflowModal?.kind === "password_expired_edit";
}

export function PortalWorkflowOverlays({
  portal,
  incomeTaxLogin,
  onClosePortalWorkflow,
}: PortalWorkflowOverlaysProps) {
  const workflowModal = portal.workflowModal;
  const workflowTitle = "title" in workflowModal ? workflowModal.title : "";
  const workflowMessage = "message" in workflowModal ? workflowModal.message : "";
  const showPortalWorkflow =
    workflowModal.kind !== "none"
    && workflowModal.kind !== "wrong_password"
    && !isPasswordExpiredWorkflow(workflowModal);

  return (
    <>
      {showPortalWorkflow ? (
        <PortalWorkflowModal
          mode={workflowModal.kind}
          title={workflowTitle}
          message={workflowMessage}
          detail={workflowModal.kind === "cdp_adopt_credentials" ? workflowModal.detail : ""}
          isBusy={
            workflowModal.kind === "profile_sync"
            || (workflowModal.kind === "cdp_login" && !workflowModal.canImport)
          }
          warning={workflowModal.kind === "profile_sync" ? workflowModal.warning : ""}
          requirementLabel={workflowModal.kind === "profile_confirm" ? workflowModal.requirement : ""}
          autoDeclineSeconds={workflowModal.kind === "profile_confirm" ? 5 : 0}
          onClose={workflowModal.kind === "profile_confirm" ? portal.declineProfileSync : onClosePortalWorkflow}
          onConfirmYes={portal.confirmProfileSync}
          onConfirmNo={portal.declineProfileSync}
          onManualContinue={workflowModal.kind === "login_waiting" && workflowModal.verification === "cdp" ? portal.importCdpLoginFlow : portal.continueManualLoginFlow}
          onCancelManual={portal.cancelManualLoginFlow}
          onStartCdpLogin={portal.startCdpLoginFlow}
          onStartCdpAdoption={portal.startCdpAdoptionFlow}
          onSubmitCdpAdoptionCredentials={portal.submitAdoptionCredentials}
          onImportCdpLogin={portal.importCdpLoginFlow}
          onCloseCdpBrowser={portal.closeCdpBrowserFlow}
          onKeepCdpBrowser={portal.keepCdpBrowserFlow}
          onMinimize={portal.minimizePortalLogin}
          onUpdatePassword={portal.openPasswordExpiredEditor}
        />
      ) : null}
      {incomeTaxLogin.dualLoginPrompt ? (
        <PortalWorkflowModal
          mode="income_tax_dual_login"
          title="Dual Login detected."
          portalLabel={incomeTaxLogin.dualLoginPrompt.label}
          message="Client / that account might already be logged in."
          detail={incomeTaxLogin.dualLoginPrompt.message}
          isBusy={incomeTaxLogin.dualLoginPrompt.isBusy}
          onClose={() => void incomeTaxLogin.closeDualLogin()}
          onOverrideDualLogin={() => void incomeTaxLogin.overrideDualLogin()}
        />
      ) : null}
    </>
  );
}
