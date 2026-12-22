import type { ClientProfileContact, ClientProfilePlace, ClientProfileSnapshot } from "./records";

type ProfileApiSnapshot = {
  collected_at_utc?: unknown;
  identity?: Record<string, unknown>;
  jurisdiction?: Record<string, unknown>;
  contacts?: Record<string, unknown>;
  places_of_business?: Record<string, unknown>;
};

const JURISDICTION_MARKER = /\s*\(Jurisdictional Office\)\s*/i;

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function contacts(value: unknown): ClientProfileContact[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object")).map((item) => ({
    name: text(item.name), designation: text(item.designation), role: text(item.role), mobile: text(item.mobile),
    email: text(item.email), address: text(item.address),
  }));
}

function places(value: unknown): ClientProfilePlace[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object")).map((item) => ({
    type: text(item.type), nature: text(item.nature), address: text(item.address),
  }));
}

export function mapClientProfileSnapshot(value: ProfileApiSnapshot | null): ClientProfileSnapshot | null {
  if (!value || typeof value !== "object") return null;
  const identity = value.identity ?? {};
  const jurisdiction = value.jurisdiction ?? {};
  const contactRows = value.contacts ?? {};
  const locations = value.places_of_business ?? {};
  return {
    collectedAtUtc: text(value.collected_at_utc),
    identity: {
      gstin: text(identity.gstin), legalName: text(identity.legal_name), tradeName: text(identity.trade_name),
      taxpayerType: text(identity.taxpayer_type), constitutionOfBusiness: text(identity.constitution_of_business),
      registrationDate: text(identity.registration_date), status: text(identity.status),
    },
    jurisdiction: { centre: text(jurisdiction.centre), state: text(jurisdiction.state) },
    contacts: {
      promotersPartners: contacts(contactRows.promoters_partners),
      authorizedSignatories: contacts(contactRows.authorized_signatories),
    },
    placesOfBusiness: { declared: places(locations.declared), geocoded: places(locations.geocoded) },
  };
}

export type DisplayJurisdiction = { kind: "Centre" | "State"; office: string; parents: string[] } | { kind: "ambiguous" | "missing" };

function markedHierarchy(value: string | null | undefined): string[] | null {
  if (!value || !JURISDICTION_MARKER.test(value)) return null;
  return value.replace(JURISDICTION_MARKER, "").split(",").map((part) => part.trim()).filter(Boolean);
}

function titleCase(value: string): string {
  return value.toLowerCase().replace(/\s*-\s*/g, "-").replace(/\b\w/g, (letter) => letter.toUpperCase()).replace(/\bIi\b/g, "II").replace(/\bI\b/g, "I");
}

function cleanPart(part: string): string {
  const match = part.match(/^\s*([^-]+?)\s*-\s*(.+)$/);
  if (!match) return titleCase(part.trim());
  const label = titleCase(match[1].trim());
  const value = titleCase(match[2].trim());
  if (label === "State" && value === "Cbic") return "";
  if (label === "Range") return /\bRange$/i.test(value) ? value : `${label} ${value}`;
  return `${value} ${label}`;
}

export function selectJurisdiction(snapshot: ClientProfileSnapshot): DisplayJurisdiction {
  const centre = markedHierarchy(snapshot.jurisdiction.centre);
  const state = markedHierarchy(snapshot.jurisdiction.state);
  if (centre && state) return { kind: "ambiguous" };
  const source = centre ?? state;
  if (!source?.length) return { kind: "missing" };
  const values = source.map(cleanPart).filter(Boolean);
  const office = values[values.length - 1] ?? "";
  if (!office) return { kind: "ambiguous" };
  return { kind: centre ? "Centre" : "State", office, parents: values.slice(0, -1).reverse() };
}

export function jurisdictionClipboardText(jurisdiction: Extract<DisplayJurisdiction, { kind: "Centre" | "State" }>): string {
  return [jurisdiction.kind, jurisdiction.office, ...jurisdiction.parents].join("\n");
}

export function normalizeContactName(value: string): string {
  return value.replace(/[^a-z0-9]/gi, "").toUpperCase();
}

export type GroupedContact = { name: string; designation: string | null; mobiles: string[]; emails: string[]; address: string | null };

export function groupContacts(rows: ClientProfileContact[]): GroupedContact[] {
  const grouped = new Map<string, GroupedContact>();
  for (const row of rows) {
    const name = row.name?.trim() || "Contact";
    const key = name.replace(/\s+/g, " ").toLocaleLowerCase();
    const current = grouped.get(key) ?? { name, designation: row.designation ?? row.role ?? null, mobiles: [], emails: [], address: row.address ?? null };
    if (row.mobile && !current.mobiles.includes(row.mobile)) current.mobiles.push(row.mobile);
    if (row.email && !current.emails.includes(row.email)) current.emails.push(row.email);
    grouped.set(key, current);
  }
  return [...grouped.values()];
}

export function formatCapturedAt(value: string | null | undefined): string {
  if (!value) return "Capture date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Capture date unavailable";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function formatRegistrationDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" }).format(date);
}
