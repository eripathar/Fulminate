import type { ReactNode } from "react";

export function ReturnSourceCard({ title, status, children }: { title: string; status?: string; children: ReactNode }) {
  return (
    <div className="preco-basic__column">
      <section className="preco-basic__section ui-section-card">
        <div className="preco-basic__section-header ui-section-header">
          <h3>{title}</h3>
        </div>
        {status ? <span className="preco-basic__status" title={status}>{status}</span> : null}
        {children}
      </section>
    </div>
  );
}
