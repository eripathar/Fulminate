const MONEY_FORMATTER = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatMoney(value: number | undefined): string {
  return MONEY_FORMATTER.format(value ?? 0);
}
