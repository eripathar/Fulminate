/** A stopped monthly operation must not start a second portal job. */
export function mayStartAnnualDownload(monthlyStatus: string | null): boolean {
  return monthlyStatus === null || !["ended", "stopped", "cancelled"].includes(monthlyStatus);
}
