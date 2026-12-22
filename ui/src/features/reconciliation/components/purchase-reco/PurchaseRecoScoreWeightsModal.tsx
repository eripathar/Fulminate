import type { PurchaseRecoScoreWeightGroup } from "../../purchaseRecoRecords";
import { PurchaseRecoModal } from "./PurchaseRecoModal";

type ScoreWeightSection = {
  title: string;
  items: Array<{ label: string; weight: string }>;
};

const scoreWeightLayout: Array<{ title: string; sections: Array<{ title: string; labels: string[] }> }> = [
  {
    title: "column-one",
    sections: [
      { title: "GSTIN", labels: ["GSTIN exact"] },
      { title: "Invoice Number", labels: ["Invoice exact raw", "Invoice exact normalized", "Invoice cleanup", "Invoice fuzzy"] },
      { title: "Supplier Name", labels: ["Name exact", "Name high sim"] },
    ],
  },
  {
    title: "column-two",
    sections: [
      { title: "Taxable Value", labels: ["Taxable exact", "Taxable strong", "Taxable probable"] },
      { title: "Tax Amount", labels: ["Tax exact", "Tax strong", "Tax probable"] },
      { title: "Import Boost", labels: ["Import boost"] },
    ],
  },
  {
    title: "column-three",
    sections: [
      { title: "Invoice Value", labels: ["Invoice value exact", "Invoice value strong", "Invoice value probable"] },
      { title: "Invoice Date", labels: ["Date exact", "Date strong", "Date probable"] },
    ],
  },
];

function buildScoreWeightColumns(groups: PurchaseRecoScoreWeightGroup[]): Array<{ title: string; sections: ScoreWeightSection[] }> {
  const weights = new Map(groups.flatMap((group) => group.items.map((item) => [item.label, item.weight])));
  return scoreWeightLayout.map((column) => ({
    title: column.title,
    sections: column.sections.map((section) => ({
      title: section.title,
      items: section.labels.flatMap((label) => {
        const weight = weights.get(label);
        return weight === undefined ? [] : [{ label, weight }];
      }),
    })).filter((section) => section.items.length > 0),
  }));
}

function compactCriterionLabel(label: string): string {
  const labels: Record<string, string> = {
    "GSTIN exact": "Exact",
    "Invoice exact raw": "Exact",
    "Invoice exact normalized": "Normalized",
    "Invoice cleanup": "Cleanup",
    "Invoice fuzzy": "Fuzzy",
    "Invoice value exact": "Exact",
    "Invoice value strong": "Strong",
    "Invoice value probable": "Probable",
    "Taxable exact": "Exact",
    "Taxable strong": "Strong",
    "Taxable probable": "Probable",
    "Tax exact": "Exact",
    "Tax strong": "Strong",
    "Tax probable": "Probable",
    "Date exact": "Exact",
    "Date strong": "Strong",
    "Date probable": "Probable",
    "Name exact": "Exact",
    "Name high sim": "Strong",
  };
  return labels[label] ?? label;
}

function scoreWeightSectionTone(title: string): "identity" | "amounts" | "date" {
  if (title === "Invoice Date" || title === "Supplier Name") return "date";
  if (title === "GSTIN" || title === "Invoice Number") return "identity";
  return "amounts";
}

function scoreWeightTier(label: string): "Exact" | "Strong" | "Probable" {
  if (label === "Import boost") return "Probable";
  if (label.includes("exact")) return "Exact";
  if (label.includes("fuzzy") || label.includes("probable")) return "Probable";
  return "Strong";
}

export function PurchaseRecoScoreWeightsModal({
  scoreWeights,
  onClose,
}: {
  scoreWeights: PurchaseRecoScoreWeightGroup[];
  onClose: () => void;
}) {
  const scoreWeightColumns = buildScoreWeightColumns(scoreWeights);

  return (
    <PurchaseRecoModal title="Score weights for Second pass" className="purchase-modal--advanced purchase-score-weights-modal" showEyebrow={false} onClose={onClose}>
      <div className="purchase-score-weights-modal__body">
        <div className="purchase-score-weights-modal__table">
          {scoreWeightColumns.map((column) => {
            return (
            <section key={column.title} className="purchase-score-weights-modal__column" aria-label="Score weight groups">
              {column.sections.map((section) => (
                <div key={section.title} className={`purchase-score-weights-modal__section purchase-score-weights-modal__section--${scoreWeightSectionTone(section.title)}`}>
                  {section.title === "Import Boost" ? section.items.map((item) => (
                    <div
                      key={item.label}
                      className="purchase-score-weights-modal__import-boost"
                      data-tier={scoreWeightTier(item.label)}
                      title="This is a experimental value and not battle tested. ymmv."
                    >
                      <span>Import Boost</span>
                      <span>{item.weight}</span>
                    </div>
                  )) : <>
                  <h4 className="purchase-score-weights-modal__section-title">{section.title}</h4>
                  {section.items.map((item) => (
                    <div key={item.label} className="purchase-score-weights-modal__item" data-tier={scoreWeightTier(item.label)}>
                      <span className="purchase-score-weights-modal__item-label">{compactCriterionLabel(item.label)}</span>
                      <span className="purchase-score-weights-modal__item-weight">{item.weight}</span>
                    </div>
                  ))}</>}
                </div>
              ))}
            </section>
            );
          })}
        </div>

      </div>
    </PurchaseRecoModal>
  );
}
