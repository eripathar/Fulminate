import { ArrowDownAZ, ArrowUpZA } from "lucide-react";
import type { ReactNode } from "react";
import { ClientSegmentPicker } from "./ClientSegmentPicker";
import type { ClientListSortDirection } from "../clientListPresentation";
import { isScopedRemote } from "../../../api/runtimeMode";

type ClientListToolbarProps = {
  hasUnsegmentedClients: boolean;
  includeNone: boolean;
  onIncludeNoneChange: (includeNone: boolean) => void;
  onSelectedSegmentsChange: (segments: string[]) => void;
  onToggleSort: () => void;
  selectedSegments: string[];
  sortDirection: ClientListSortDirection;
  selectionAction?: ReactNode;
};

export function ClientListToolbar({
  hasUnsegmentedClients,
  includeNone,
  onIncludeNoneChange,
  onSelectedSegmentsChange,
  onToggleSort,
  selectedSegments,
  sortDirection,
  selectionAction,
}: ClientListToolbarProps) {
  const isAscending = sortDirection === "asc";
  const currentOrder = isAscending ? "A to Z" : "Z to A";
  const nextOrder = isAscending ? "Z to A" : "A to Z";

  return (
    <div className="client-list-toolbar section-label-row">
      <button
        className="client-list-toolbar__sort"
        type="button"
        aria-label={`Sorted ${currentOrder}. Activate to sort ${nextOrder}.`}
        onClick={onToggleSort}
      >
        {isAscending ? <ArrowDownAZ size={17} aria-hidden="true" /> : <ArrowUpZA size={17} aria-hidden="true" />}
      </button>
      <div className="section-label-row__line" />
      <ClientSegmentPicker
        filterLabel="All Clients"
        hasUnsegmentedClients={hasUnsegmentedClients}
        includeNone={includeNone}
        mode="filter"
        onChange={onSelectedSegmentsChange}
        onIncludeNoneChange={onIncludeNoneChange}
        selected={selectedSegments}
        showManagement={!isScopedRemote()}
      />
      {selectionAction}
    </div>
  );
}
