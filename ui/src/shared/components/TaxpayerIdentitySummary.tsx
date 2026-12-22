import { Fragment, type ReactElement } from "react";

export function TaxpayerIdentitySummary({ constitution, status, registrationDate }: {
  constitution: string | null | undefined;
  status: string | null | undefined;
  registrationDate: string | null | undefined;
}) {
  const items = [
    constitution ? <span key="constitution">{constitution}</span> : null,
    status ? <span key="status" className={statusToneClass(status)}>{status}</span> : null,
    registrationDate ? <span key="registration">Registered {registrationDate}</span> : null,
  ].filter((item): item is ReactElement => item !== null);
  return <p className="taxpayer-identity-summary">{items.map((item, index) => <Fragment key={item.key}>{index ? <span className="taxpayer-identity-summary__separator"> · </span> : null}{item}</Fragment>)}</p>;
}

function statusToneClass(status: string): string {
  if (/\bcancell?ed\b/i.test(status)) return "taxpayer-identity-summary__status taxpayer-identity-summary__status--cancelled";
  if (/\bsuspend(?:ed|ion)?\b/i.test(status)) return "taxpayer-identity-summary__status taxpayer-identity-summary__status--suspended";
  if (/\bactive\b/i.test(status)) return "taxpayer-identity-summary__status taxpayer-identity-summary__status--active";
  return "taxpayer-identity-summary__status";
}
