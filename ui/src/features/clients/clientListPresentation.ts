import type { ClientRecord } from "./records";

export type ClientListSortDirection = "asc" | "desc";

export function filterAndSortClients(
  clients: ClientRecord[],
  selectedSegments: string[],
  includeNone: boolean,
  search: string,
  direction: ClientListSortDirection,
): ClientRecord[] {
  const selected = new Set(selectedSegments);
  const query = search.trim().toLocaleLowerCase();
  return clients
    .filter((client) => selected.size === 0 && !includeNone
      || client.segments.some((segment) => selected.has(segment))
      || (includeNone && client.segments.length === 0))
    .filter((client) => !query || [client.displayName, client.gstin, client.username, client.name, client.mobile, client.email]
      .some((value) => hasOrderedCharacters(value.toLocaleLowerCase(), query)))
    .sort((left, right) => compareClients(left, right, direction));
}

function hasOrderedCharacters(value: string, query: string): boolean {
  let queryIndex = 0;
  for (const character of value) {
    if (character === query[queryIndex]) {
      queryIndex += 1;
      if (queryIndex === query.length) return true;
    }
  }
  return false;
}

export function hasUnsegmentedClients(clients: ClientRecord[]): boolean {
  return clients.some((client) => client.segments.length === 0);
}

function compareClients(left: ClientRecord, right: ClientRecord, direction: ClientListSortDirection): number {
  const multiplier = direction === "asc" ? 1 : -1;
  for (const result of [
    compareText(clientSortLabel(left), clientSortLabel(right)),
    compareText(left.username, right.username),
    compareText(left.clientId, right.clientId),
  ]) {
    if (result !== 0) return result * multiplier;
  }
  return 0;
}

function clientSortLabel(client: ClientRecord): string {
  return client.name.trim() || client.username.trim();
}

function compareText(left: string, right: string): number {
  return left.trim().localeCompare(right.trim(), "en", { sensitivity: "accent" });
}
