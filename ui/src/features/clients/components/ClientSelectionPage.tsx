import { useEffect, useMemo, useRef, useState } from "react";
import { useAppStatus } from "../../../app/status/AppStatusContext";
import { WorkspaceIcon } from "../../../app/shell/WorkspaceIcon";
import { GoldDustBackdrop } from "../../../shared/components/GoldDustBackdrop";
import { buildBackendUnavailableMessage, resolveBaseUrl } from "../../../api/client";
import { FilingStatusDemoDialog, FilingStatusHeading, FilingStatusRowExtras, FilingStatusTableHeader, FilingStatusToolbar, useFilingStatusClientFilter, useFilingStatusMorph } from "../../filingStatus/FilingStatusMorph";
import { FilingStatusSyncDialog } from "../../filingStatus/FilingStatusSyncDialog";
import { formatClientIdentityLabel } from "../clientIdentityLabel";
import type { IncomeTaxCredentialKind } from "../incomeTaxApi";
import { filterAndSortClients, hasUnsegmentedClients, type ClientListSortDirection } from "../clientListPresentation";
import type { ClientRecord } from "../records";
import { ClientListToolbar } from "./ClientListToolbar";
import { ClientSelectionActions } from "./ClientSelectionActions";
import { isScopedRemote } from "../../../api/runtimeMode";

function UpcomingUnreadBadge({ count }: { count?: number | null }) {
  if (count === null) return <span className="upcoming-unread-badge upcoming-unread-badge--unavailable" role="img" aria-label="Saved notices unavailable" title="Saved notices unavailable">!</span>;
  if (!count) return null;
  return <span className="upcoming-unread-badge" role="img" aria-label={`${count} unread GST ${count === 1 ? "notice" : "notices"}`}>
    {count}
  </span>;
}

type ClientSelectionPageProps = {
  clients: ClientRecord[];
  noticeUnreadByClient?: ReadonlyMap<string, number | null>;
  isLoading: boolean;
  loadError: string;
  connectingClientKey: string | null;
  incomeTaxLoginKey: string | null;
  incomeTaxMessage: string;
  pendingCredentialClient: ClientRecord | null;
  onContinuePendingClient: () => void;
  onOpenAddClient: () => void;
  onOpenManage?: () => void;
  onEditClient: (client: ClientRecord) => void;
  onLoginClient: (client: ClientRecord) => void;
  onIncomeTaxLogin: (client: ClientRecord, kind: IncomeTaxCredentialKind) => void;
  onOpenIncomeTaxClient: (client: ClientRecord, startLogin?: boolean) => void;
  onRetryLoad: () => void;
  onSelectClient: (client: ClientRecord) => void;
  onExitFilingStatus?: () => void;
  requireGstCredentials?: boolean;
  variant?: "default" | "search_tp" | "filing_status";
  selectionMode?: {
    selectedClientIds: string[];
    onSelectedClientIdsChange: (clientIds: string[]) => void;
    onDone: () => void;
    onCancel: () => void;
    title?: string;
  };
};

export function ClientSelectionPage({
  clients,
  noticeUnreadByClient,
  isLoading,
  loadError,
  connectingClientKey,
  incomeTaxLoginKey,
  incomeTaxMessage,
  pendingCredentialClient,
  onContinuePendingClient,
  onOpenAddClient,
  onOpenManage,
  onEditClient,
  onLoginClient,
  onIncomeTaxLogin,
  onOpenIncomeTaxClient,
  onRetryLoad,
  onSelectClient,
  onExitFilingStatus,
  requireGstCredentials = false,
  variant = "default",
  selectionMode,
}: ClientSelectionPageProps) {
  const { pushStatus } = useAppStatus();
  const [search, setSearch] = useState("");
  const [selectedSegments, setSelectedSegments] = useState<string[]>([]);
  const [includeNone, setIncludeNone] = useState(false);
  const [sortDirection, setSortDirection] = useState<ClientListSortDirection>("asc");
  const [failedPhotoKeys, setFailedPhotoKeys] = useState<Record<string, true>>({});
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const clientRowRefs = useRef<Array<HTMLDivElement | null>>([]);
  const lastToastErrorRef = useRef("");
  const backendUnavailableMessage = buildBackendUnavailableMessage(resolveBaseUrl());
  const shouldHideInlineLoadError = loadError === backendUnavailableMessage;
  const isSearchTpVariant = variant === "search_tp";
  const isFilingStatusVariant = variant === "filing_status";
  const isSelectionMode = Boolean(selectionMode);
  const filingStatus = useFilingStatusMorph(isFilingStatusVariant, onExitFilingStatus);
  const filingClients = useFilingStatusClientFilter(clients, isFilingStatusVariant, selectedSegments, includeNone);

  const visibleClients = useMemo(() => {
    const sourceClients = isFilingStatusVariant ? filingClients.filteredClients : clients;
    const credentialedClients = requireGstCredentials
      ? sourceClients.filter((client) => (isScopedRemote() ? Boolean(client.gstin.trim()) : Boolean(client.gstUsername.trim())) && client.hasPassword)
      : sourceClients;
    return filterAndSortClients(credentialedClients, selectedSegments, includeNone, search, sortDirection);
  }, [clients, filingClients.filteredClients, includeNone, isFilingStatusVariant, requireGstCredentials, search, selectedSegments, sortDirection]);

  const filterSource = isFilingStatusVariant
    ? clients.filter((client) => Boolean(client.gstin.trim()))
    : requireGstCredentials ? clients.filter((client) => (isScopedRemote() ? Boolean(client.gstin.trim()) : Boolean(client.gstUsername.trim())) && client.hasPassword) : clients;

  useEffect(() => {
    searchInputRef.current?.focus();
  }, []);

  useEffect(() => {
    const dismissKeyboardOnTouchScroll = () => {
      if (document.activeElement === searchInputRef.current) searchInputRef.current?.blur();
    };
    window.addEventListener("touchmove", dismissKeyboardOnTouchScroll, { passive: true });
    return () => window.removeEventListener("touchmove", dismissKeyboardOnTouchScroll);
  }, []);

  useEffect(() => {
    if (!loadError) {
      lastToastErrorRef.current = "";
      return;
    }

    if (loadError === backendUnavailableMessage && lastToastErrorRef.current !== loadError) {
      lastToastErrorRef.current = loadError;
      pushStatus({ category: "GENERAL_ERROR", message: loadError });
    }
  }, [backendUnavailableMessage, loadError, pushStatus]);

  function getSingleVisibleClient() {
    if (visibleClients.length !== 1) {
      return null;
    }
    return visibleClients[0] ?? null;
  }

  function focusClientRow(index: number) {
    if (visibleClients.length === 0) {
      return;
    }
    const wrappedIndex = (index + visibleClients.length) % visibleClients.length;
    clientRowRefs.current[wrappedIndex]?.focus();
  }

  function focusSearchInput(insertText = "") {
    const input = searchInputRef.current;
    const nextValue = `${input?.value ?? ""}${insertText}`;
    if (insertText) {
      setSearch(nextValue);
    }
    input?.focus();
    queueMicrotask(() => {
      input?.setSelectionRange(nextValue.length, nextValue.length);
    });
  }

  function handleSearchSubmit(withLogin: boolean) {
    const targetClient = getSingleVisibleClient();
    if (!targetClient) {
      return;
    }
    const isIncomeTaxOnlyClient = targetClient.hasIncomeTaxCredentials && !targetClient.hasPassword;
    if (isIncomeTaxOnlyClient && !isScopedRemote()) {
      onOpenIncomeTaxClient(targetClient, withLogin);
      return;
    }
    if (withLogin) {
      onLoginClient(targetClient);
      return;
    }
    onSelectClient(targetClient);
  }

  function toggleClientSelection(clientId: string) {
    if (!selectionMode) return;
    selectionMode.onSelectedClientIdsChange(
      selectionMode.selectedClientIds.includes(clientId)
        ? selectionMode.selectedClientIds.filter((item) => item !== clientId)
        : [...selectionMode.selectedClientIds, clientId],
    );
  }

  return (
    <section className={`client-selection-page${isFilingStatusVariant ? " client-selection-page--filing-status" : ""}`} data-testid="client-selection-page">
      <GoldDustBackdrop className="gold-dust--client-page" />
      <div className="client-selection-page__panel-wrap">
        <div className="glass-panel glass-panel--large">
        <div className="glass-panel__shine" />

        <div className="client-selection-page__header">
          <div>
            {isFilingStatusVariant ? <FilingStatusHeading onBack={onExitFilingStatus} /> : (
              <h1 className="client-selection-page__title">
                <span>{isSelectionMode ? selectionMode?.title ?? "Choose clients for backup" : isSearchTpVariant ? "Choose client to continue" : "Select client to begin"}</span>
              </h1>
            )}
          </div>

          {selectionMode ? (
            <div className="client-selection-page__header-actions">
              <button
                className="pill-button"
                type="button"
                onClick={() => selectionMode.onSelectedClientIdsChange(selectionMode.selectedClientIds.length === clients.length ? [] : clients.map((client) => client.clientId))}
              >
                {selectionMode.selectedClientIds.length === clients.length ? "Clear all" : `Select all ${clients.length}`}
              </button>
              <button className="pill-button" type="button" onClick={selectionMode.onCancel}>Cancel</button>
              <button className="pill-button" type="button" onClick={selectionMode.onDone}>Use {selectionMode.selectedClientIds.length} clients</button>
            </div>
          ) : variant === "default" && !isScopedRemote() ? (
            <div className="client-selection-page__header-actions">
              <button className="pill-button" type="button" aria-label="Manage clients" onClick={onOpenManage}>
                <WorkspaceIcon name="users" />
                <span>Manage</span>
              </button>
              <button className="pill-button" type="button" aria-label="New client" onClick={onOpenAddClient}>
                <WorkspaceIcon name="person_add" />
                <span>New client</span>
              </button>
            </div>
          ) : null}
        </div>

        <div className="client-selection-page__toolbar">
        <div className="search-field">
          <span className="search-field__icon">
            <WorkspaceIcon name="search" />
          </span>
          <input
            ref={searchInputRef}
            type="text"
            placeholder={isFilingStatusVariant ? "Client or GSTIN" : "Search or pick client..."}
            aria-label="Search clients"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => {
              if (isFilingStatusVariant) return;
              if (event.key === "ArrowDown") {
                event.preventDefault();
                focusClientRow(0);
                return;
              }
              if (event.key !== "Enter") {
                if (event.ctrlKey || event.metaKey) {
                  const targetClient = getSingleVisibleClient();
                  const key = event.key.toLowerCase();
                  if (targetClient && key === "g") {
                    event.preventDefault();
                    onLoginClient(targetClient);
                  } else if (targetClient && key === "i" && !isScopedRemote()) {
                    event.preventDefault();
                    onOpenIncomeTaxClient(targetClient);
                  } else if (targetClient && key === "t" && !isScopedRemote()) {
                    event.preventDefault();
                    onIncomeTaxLogin(targetClient, "tds");
                  }
                }
                return;
              }
              event.preventDefault();
              handleSearchSubmit(event.ctrlKey);
            }}
          />
        </div>
        {isFilingStatusVariant ? <FilingStatusToolbar onSync={filingStatus.openSyncDialog} onDemoAction={filingStatus.openDialog} /> : null}
        </div>

        <ClientListToolbar
          hasUnsegmentedClients={hasUnsegmentedClients(filterSource)}
          includeNone={includeNone}
          onIncludeNoneChange={setIncludeNone}
          onSelectedSegmentsChange={setSelectedSegments}
          onToggleSort={() => setSortDirection((current) => current === "asc" ? "desc" : "asc")}
          selectedSegments={selectedSegments}
          sortDirection={sortDirection}
          selectionAction={isFilingStatusVariant ? <div id="filing-status-mobile-actions" /> : undefined}
        />

        {isFilingStatusVariant ? <FilingStatusTableHeader hasClients={visibleClients.length > 0} onDemoAction={filingStatus.openDialog} /> : null}

        {isLoading || (isFilingStatusVariant && filingClients.isLoading) ? <div className="client-state-card">Loading clients...</div> : null}

        {!isLoading && loadError && !shouldHideInlineLoadError ? (
          <div className="client-state-card">
            <p>{loadError}</p>
            <button className="ghost-button" type="button" onClick={onRetryLoad}>
              Retry
            </button>
          </div>
        ) : null}

        {!isLoading && !(isFilingStatusVariant && filingClients.isLoading) && !loadError ? (
          <>
          {incomeTaxMessage ? <div className="client-state-card">{incomeTaxMessage}</div> : null}
          <div className="client-list">
            {visibleClients.length === 0 ? (
              <div className="client-state-card">
                {requireGstCredentials
                  ? "No clients with GST credentials are available."
                  : search.trim() && (selectedSegments.length || includeNone) ? "Change the search or filters to find clients." : selectedSegments.length || includeNone ? "Change the filters to find clients." : search.trim() ? "Change the search to find clients." : "Add a client to get started."}
              </div>
            ) : (
              visibleClients.map((client, index) => {
                const clientKey = `${client.username}-${client.gstin}`;
                const photoAvailable = Boolean(client.clientPhotoDataUrl) && !failedPhotoKeys[clientKey];
                const incomeTaxCredentialClass = client.hasIncomeTaxCredentials
                  ? "client-row-card__action--credential-present"
                  : "client-row-card__action--credential-missing";
                const tdsCredentialClass = client.hasTdsCredentials
                  ? "client-row-card__action--credential-present"
                  : "client-row-card__action--credential-missing";
                const gstCredentialClass = client.username.trim() && client.hasPassword
                  ? "client-row-card__action--credential-present"
                  : "client-row-card__action--credential-missing";
                const isIncomeTaxOnlyClient = client.hasIncomeTaxCredentials && !client.hasPassword;
                const openClient = () => {
                  if (isSelectionMode) {
                    toggleClientSelection(client.clientId);
                    return;
                  }
                  if (isIncomeTaxOnlyClient && !isScopedRemote()) {
                    onOpenIncomeTaxClient(client);
                    return;
                  }
                  onSelectClient(client);
                };
                return (
                <div
                  key={clientKey}
                  ref={(element) => {
                    clientRowRefs.current[index] = element;
                  }}
                  className="client-row-card"
                  role={isFilingStatusVariant ? undefined : "button"}
                  tabIndex={isFilingStatusVariant ? undefined : 0}
                  onClick={isFilingStatusVariant ? undefined : openClient}
                  onKeyDown={(event) => {
                    if (isFilingStatusVariant) return;
                    if (event.key.length === 1 && event.key !== " " && !event.ctrlKey && !event.metaKey && !event.altKey) {
                      event.preventDefault();
                      focusSearchInput(event.key);
                      return;
                    }
                    if (event.target !== event.currentTarget) return;
                    if (event.key === "ArrowDown") {
                      event.preventDefault();
                      focusClientRow(index + 1);
                      return;
                    }
                    if (event.key === "ArrowUp") {
                      event.preventDefault();
                      if (index === 0) {
                        focusSearchInput();
                      } else {
                        focusClientRow(index - 1);
                      }
                      return;
                    }
                    if (event.key === "Backspace") {
                      event.preventDefault();
                      focusSearchInput();
                      return;
                    }
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      openClient();
                    }
                  }}
                >
                  {isFilingStatusVariant ? <span className={`filing-morph__checkbox${index === 0 ? " filing-morph__checkbox--selected" : ""}`} aria-hidden="true" /> : null}
                  {selectionMode ? (
                    <input
                      className="client-row-card__selection-checkbox"
                      type="checkbox"
                      checked={selectionMode.selectedClientIds.includes(client.clientId)}
                      aria-label={`Select ${client.displayName}`}
                      onClick={(event) => event.stopPropagation()}
                      onChange={() => toggleClientSelection(client.clientId)}
                    />
                  ) : <div className="client-row-card__avatar">
                    {photoAvailable ? (
                      <img
                        className="client-row-card__avatar-image"
                        src={client.clientPhotoDataUrl}
                        alt=""
                        loading="lazy"
                        onError={() => {
                          setFailedPhotoKeys((current) => (current[clientKey] ? current : { ...current, [clientKey]: true }));
                        }}
                      />
                    ) : (
                      buildInitials(client)
                    )}
                  </div>}
                  <div className="client-row-card__body">
                    <div className="upcoming-client-name">
                      <span className="client-row-card__title" title={client.name || client.username}>{client.name || client.username}</span>
                      <UpcomingUnreadBadge count={noticeUnreadByClient?.get(client.clientId)} />
                    </div>
                    <div className="client-row-card__meta u-mono-code u-allow-select" title={formatClientIdentityLabel(client, "gst")}>
                      {formatClientIdentityLabel(client, "gst")}
                    </div>
                  </div>
                  {!isFilingStatusVariant && connectingClientKey === clientKey ? (
                    <span className="client-row-card__status">Connecting...</span>
                  ) : null}
                  {variant === "default" && !isSelectionMode ? <ClientSelectionActions client={client} connecting={connectingClientKey === clientKey} incomeTaxLoginKey={incomeTaxLoginKey} incomeTaxCredentialClass={incomeTaxCredentialClass} tdsCredentialClass={tdsCredentialClass} gstCredentialClass={gstCredentialClass} onEditClient={onEditClient} onOpenIncomeTaxClient={onOpenIncomeTaxClient} onIncomeTaxLogin={onIncomeTaxLogin} onLoginClient={onLoginClient} /> : null}
                  {isFilingStatusVariant ? <FilingStatusRowExtras client={client} onDemoAction={filingStatus.openDialog} /> : null}
                </div>
                );
              })
            )}
          </div>
          </>
        ) : null}

        {pendingCredentialClient && !isScopedRemote() ? (
          <div className="client-inline-credentials glass-panel">
            <div className="glass-panel__shine" />
            <div className="client-inline-credentials__header">
              <div>
                <p className="client-inline-credentials__eyebrow">Credentials missing</p>
                <h2 className="client-inline-credentials__title">{pendingCredentialClient.displayName}</h2>
              </div>
              <span className="status-pill status-pill--warn">Password required</span>
            </div>

            <label className="client-inline-credentials__field">
              <span>Username</span>
              <input type="text" value={pendingCredentialClient.username} readOnly />
            </label>

            <div className="client-inline-credentials__actions">
              <button className="pill-button" type="button" onClick={onContinuePendingClient}>
                Open secure editor
              </button>
            </div>
          </div>
        ) : null}
        </div>
      </div>
      <FilingStatusDemoDialog open={filingStatus.dialogOpen} onClose={filingStatus.closeDialog} />
      <FilingStatusSyncDialog
        open={filingStatus.syncDialogOpen}
        availableSegments={filingClients.availableSegments}
        initialSegments={selectedSegments}
        onClose={filingStatus.closeSyncDialog}
        onSyncAll={filingStatus.finishSync}
      />
    </section>
  );
}

function buildInitials(client: ClientRecord): string {
  const label = (client.name || client.username || "CL").trim();
  const parts = label.split(/\s+/).filter(Boolean);
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  return parts
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
}
