import { requestJson } from "../../api/client";

type FilingStatusFilterResponse = {
  segments: string[];
  client_keys: string[];
};

export async function fetchFilingStatusClients(segments: string[], includeUnsegmented: boolean) {
  const query = new URLSearchParams();
  segments.forEach((segment) => query.append("segments", segment));
  if (includeUnsegmented) query.set("include_unsegmented", "true");
  const response = await requestJson<FilingStatusFilterResponse>(`/filing-status/clients?${query}`);
  return {
    segments: response.segments,
    clientKeys: new Set(response.client_keys),
  };
}
