import { requestJson } from "../../api/client";

export type ContactPerson = { salutation: string; name: string; mobile: string; email: string; source: string; updatedAt?: string };

type RawContact = { salutation: string; name: string; mobile: string; email: string; source: string; updated_at?: string };

const fromRaw = (raw: RawContact | null): ContactPerson | null => raw
  ? { salutation: raw.salutation, name: raw.name, mobile: raw.mobile, email: raw.email, source: raw.source, updatedAt: raw.updated_at }
  : null;

const path = (clientId: string) => `/clients/${encodeURIComponent(clientId)}/contact-person`;

export async function fetchContactPerson(clientId: string): Promise<ContactPerson | null> {
  return fromRaw((await requestJson<{ contact: RawContact | null }>(path(clientId))).contact);
}

export async function saveContactPerson(clientId: string, contact: ContactPerson): Promise<ContactPerson> {
  const response = await requestJson<{ contact: RawContact }>(path(clientId), {
    method: "PUT",
    body: JSON.stringify({ salutation: contact.salutation, name: contact.name, mobile: contact.mobile, email: contact.email, source: contact.source }),
  });
  return fromRaw(response.contact)!;
}

export async function removeContactPerson(clientId: string): Promise<void> {
  await requestJson<{ removed: boolean }>(path(clientId), { method: "DELETE" });
}
