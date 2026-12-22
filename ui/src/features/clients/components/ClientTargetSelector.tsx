import { useMemo, useState } from "react";
import { UserPlus, UserRoundPen } from "lucide-react";
import type { ClientRecord, SegmentCatalogItem } from "../records";
import { ClientSegmentPicker } from "./ClientSegmentPicker";
import { ClientSelectionModal } from "./ClientSelectionModal";

export type ClientTargetSelection = {
  clientIds: string[];
  segmentIds: string[];
};

type Props = {
  clients: ClientRecord[];
  segments: SegmentCatalogItem[];
  selection: ClientTargetSelection;
  clientsLoading?: boolean;
  clientError?: string;
  segmentsLoaded?: boolean;
  segmentError?: string;
  disabled?: boolean;
  onChange: (selection: ClientTargetSelection) => void;
  onRetry?: () => void;
};

export function ClientTargetSelector({
  clients,
  clientError = "",
  clientsLoading = false,
  disabled = false,
  onChange,
  onRetry = () => undefined,
  segments,
  segmentError = "",
  segmentsLoaded = true,
  selection,
}: Props) {
  const [clientPickerOpen, setClientPickerOpen] = useState(false);
  const segmentNamesById = useMemo(() => new Map(segments.map((segment) => [segment.segmentId, segment.displayName])), [segments]);
  const selectedSegmentNames = selection.segmentIds.map((id) => segmentNamesById.get(id)).filter((name): name is string => Boolean(name));
  const selectedClientNames = selection.clientIds.map((id) => clientLabel(clients.find((client) => client.clientId === id)));
  const missingClientCount = selection.clientIds.filter((id) => !clients.some((client) => client.clientId === id)).length;
  const missingSegmentCount = selection.segmentIds.filter((id) => !segmentNamesById.has(id)).length;
  const hasOverlap = useMemo(() => {
    const selectedClientIds = new Set(selection.clientIds);
    const selectedSegmentNamesSet = new Set(selectedSegmentNames);
    for (const client of clients) {
      const selectedMemberships = client.segments.filter((segment) => selectedSegmentNamesSet.has(segment));
      if (selectedMemberships.length > 1 || (selectedMemberships.length > 0 && selectedClientIds.has(client.clientId))) return true;
    }
    return false;
  }, [clients, selectedSegmentNames, selection.clientIds]);
  const updateClients = (clientIds: string[]) => onChange({ ...selection, clientIds });
  const updateSegments = (names: string[]) => {
    const ids = names
      .map((name) => segments.find((segment) => segment.displayName === name)?.segmentId)
      .filter((id): id is string => Boolean(id));
    onChange({ ...selection, segmentIds: ids });
  };

  return (
    <div className="schedule-target-selector">
      <h3>Choose Target</h3>
      <div className="schedule-target-selector__rows">
        <div className="schedule-target-selector__row">
          <span className="schedule-target-selector__label">Segments</span>
          <ClientSegmentPicker
            catalogOverride={segments}
            disabled={disabled || !segmentsLoaded}
            filterLabel={selection.segmentIds.length ? "Edit segments" : "Add segments"}
            mode="filter"
            onChange={updateSegments}
            selected={selectedSegmentNames}
            selectionOnly
          />
        </div>
        <div className="schedule-target-selector__row">
          <span className="schedule-target-selector__label">Clients</span>
          <span className="schedule-target-selector__value" title={formatSelectedNames(selectedClientNames)}>
            {selection.clientIds.length ? <SelectedClientNames names={selectedClientNames} /> : "No clients selected"}
          </span>
          <button className="schedule-target-selector__edit" type="button" aria-label={selection.clientIds.length ? "Edit clients" : "Add clients"} title={selection.clientIds.length ? "Edit clients" : "Add clients"} disabled={disabled || clientsLoading} onClick={() => setClientPickerOpen(true)}>
            {selection.clientIds.length ? <UserRoundPen size={17} aria-hidden="true" /> : <UserPlus size={17} aria-hidden="true" />}
          </button>
        </div>
      </div>
      {hasOverlap ? <p className="schedule-target-selector__overlap">Overlapping clients will be deduplicated.</p> : null}
      {missingClientCount || missingSegmentCount ? <p className="schedule-target-selector__error" role="alert">Some selected targets are no longer available. Reload the target lists before continuing.<button type="button" onClick={onRetry}>Reload</button></p> : null}
      {clientError ? <div className="schedule-target-selector__error" role="alert">{clientError}<button type="button" onClick={onRetry}>Retry clients</button></div> : null}
      {segmentError ? <div className="schedule-target-selector__error" role="alert">{segmentError}<button type="button" onClick={onRetry}>Retry segments</button></div> : null}
      <ClientSelectionModal
        open={clientPickerOpen}
        clients={clients}
        isLoading={clientsLoading}
        loadError={clientError}
        selectedClientIds={selection.clientIds}
        title="Choose clients"
        onSelectedClientIdsChange={updateClients}
        onDone={() => setClientPickerOpen(false)}
        onCancel={() => setClientPickerOpen(false)}
        onRetryLoad={onRetry}
      />
    </div>
  );
}

export function formatSelectedNames(names: string[]): string {
  if (!names.length) return "";
  return names.length <= 3 ? names.join(", ") : `${names.slice(0, 3).join(", ")}, +${names.length - 3}`;
}

function clientLabel(client: ClientRecord | undefined): string {
  return client?.name?.trim() || client?.displayName?.trim() || "Unavailable client";
}

function SelectedClientNames({ names }: { names: string[] }) {
  return <span className="schedule-target-selector__name-list">
    {names.slice(0, 3).map((name, index) => <span key={`${name}-${index}`}>{name}</span>)}
    {names.length > 3 ? <span>+{names.length - 3}</span> : null}
  </span>;
}
