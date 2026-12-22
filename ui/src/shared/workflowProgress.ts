// API facts only. The expanded and collapsed views use the same activity rows.
export type ActivityState = "upcoming" | "running" | "waiting" | "completed" | "issues" | "failed" | "skipped" | "stopping" | "stopped";
export type WorkflowProgress = {
  activities: { key: string; message: string; state?: ActivityState | null }[];
  current: string | null;
  needs_attention: boolean;
  month_progress?: { checked: number; total: number } | null;
};

type MatchingActivity = {
  complete: boolean;
  pairs: [number, number] | null;
  groups: [number, number] | null;
  route?: string;
  minimal?: boolean;
  pairLabel?: string;
  percent?: number;
  metrics: [string, string | undefined][];
  eta?: string;
};
type PeriodOutcome = "loaded" | "unsupported" | "skipped" | "warning" | "unavailable";
type PeriodActivity = { total?: number; outcomes: Map<string, PeriodOutcome> };
export type ActivityRow = {
  key: string;
  message: string;
  rawMessages: string[];
  state?: ActivityState | null;
  matching?: MatchingActivity;
  periods?: { summary: string; warning?: string };
  summary?: string;
  compactDetail?: string;
};
export type ActivityView = { rows: ActivityRow[]; current: string | null; needsAttention: boolean; monthProgress?: { checked: number; total: number } | null };

export function flattenActivityMessage(message: string): string {
  return message.split(/\r?\n/).map(part => part.trim()).filter(Boolean).join(" · ");
}

const MATCHING_STAGE = "Pass 1 · Stage B GSTIN matching";
const MISSING_MATCHING_STAGE = "Pass 1 · Missing GSTIN matching";
const MINIMAL_MATCHING_STAGE = "Minimal indicator matching";
const PURCHASE_PREFIX = "2B Purchase Reco V2: ";
const PERIOD_TOTAL = /^2B rows: Processing (\d+) period\(s\) with \d+ thread\(s\)\.\.\.$/;
const PERIOD_RESULT = /^2B rows: ([A-Za-z]{3} \d{2}) \| (rows=\d+(?: \| skipped=(\d+) \| unsupported_sections=(\d+))?|file missing|parse error; this output is incomplete\.|Error: .+)$/;
const SUPPLIED_PERIOD = /^Read supplied GSTR-2B rows for ((?:0[1-9]|1[0-2])\d{4})\.$/;
export const activityNumber = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

function parsePair(value?: string): [number, number] | null {
  const match = value?.match(/^([\d,]+)\s*\/\s*([\d,]+)$/);
  if (!match) return null;
  const first = Number(match[1].replace(/,/g, ""));
  const second = Number(match[2].replace(/,/g, ""));
  return Number.isSafeInteger(first) && Number.isSafeInteger(second) ? [first, second] : null;
}

function matchingActivity(message: string, missing = false, minimal = false): MatchingActivity {
  const fields = new Map(message.split(/\r?\n| · /).flatMap((line): [string, string][] => {
    const separator = line.indexOf(": ");
    return separator < 0 ? [] : [[line.slice(0, separator), line.slice(separator + 2)]];
  }));
  const groups = parsePair(fields.get("GSTIN group"));
  const pairs = parsePair(fields.get(minimal ? "Rows" : missing ? "Candidate pairs" : "All pairs"));
  const speed = fields.get("Speed")?.match(/^([\d,]+) (?:pairs|candidate rows)\/sec$/);
  const rate = speed ? Number(speed[1].replace(/,/g, "")) : undefined;
  const prior = fields.get("Confirmed before Stage B")?.match(/^[\d,]+$/)?.[0];
  return {
    complete: fields.get("Status") === "complete",
    pairs,
    groups,
    minimal,
    route: missing ? fields.get("Route") : undefined,
    pairLabel: minimal ? "rows processed" : missing ? "candidates checked / route estimate" : undefined,
    percent: !missing && pairs && pairs[1] > 0 ? Number((100 * pairs[0] / pairs[1]).toFixed(1)) : undefined,
    metrics: [
      [minimal ? "Candidates evaluated" : missing ? "Route" : "GSTIN groups", minimal ? fields.get("Candidate rows evaluated") : missing ? fields.get("Route") : groups?.join("/")],
      ["Elapsed", fields.get("Stage elapsed")],
      ["Speed", rate === undefined ? undefined : rate >= 1000 ? `${activityNumber.format(rate / 1000)}k/s` : `${rate}/s`],
      [minimal ? "Matches found" : "Prior matches", minimal ? fields.get("Matches found") : prior === undefined ? undefined : activityNumber.format(Number(prior.replace(/,/g, "")))],
      ["Memory", fields.get("RAM")],
      ["Peak", fields.get("Peak")],
      ["Available system RAM", fields.get("Available system RAM")],
    ],
    eta: fields.get("Estimated remaining"),
  };
}

function sameMatchingInvocation(previous: MatchingActivity, next: MatchingActivity): boolean {
  if (previous.minimal || next.minimal) {
    return !!previous.minimal && !!next.minimal && !previous.complete && !!previous.pairs && !!next.pairs
      && previous.pairs[1] === next.pairs[1] && next.pairs[0] >= previous.pairs[0];
  }
  if (previous.route || next.route) {
    return !previous.complete && !!previous.route && previous.route === next.route
      && !!previous.pairs && !!next.pairs && next.pairs[0] >= previous.pairs[0]
      && next.pairs[1] === previous.pairs[1];
  }
  if (previous.complete || !previous.groups || !next.groups || !previous.pairs || !next.pairs) return false;
  const [group, groupTotal] = next.groups;
  const [processed, pairTotal] = next.pairs;
  return groupTotal === previous.groups[1] && pairTotal === previous.pairs[1]
    && processed >= previous.pairs[0]
    && (group === previous.groups[0] + 1
      || (group === previous.groups[0] && (processed > previous.pairs[0] || next.complete)));
}

function periodSummary({ total, outcomes }: PeriodActivity): NonNullable<ActivityRow["periods"]> {
  const count = (outcome: PeriodOutcome) => [...outcomes.values()].filter(value => value === outcome).length;
  const warnings: [number, string][] = [
    [count("unsupported"), "with unsupported sections"],
    [count("skipped"), "with skipped rows"],
    [count("warning"), "with parsing warnings"],
    [count("unavailable"), "unavailable"],
  ];
  const checked = outcomes.size;
  const countText = total === undefined ? checked : `${checked}/${total}`;
  const unit = checked === 1 && (total ?? 1) === 1 ? "period" : "periods";
  const incomplete = count("unavailable") > 0 || total === undefined || checked !== total;
  return {
    summary: `${countText} ${unit}${incomplete ? " checked" : ""}`,
    warning: warnings.filter(([value]) => value > 0).map(([value, label]) => `${value} period${value === 1 ? "" : "s"} ${label}`).join(" · ") || undefined,
  };
}

function reconciliationRows(progress: WorkflowProgress): Pick<ActivityView, "rows" | "current"> {
  const rows: ActivityRow[] = [];
  let current = progress.current;
  const isPurchase = progress.activities.some(row => row.message.startsWith(PURCHASE_PREFIX));
  let periodRun: PeriodActivity | undefined;
  for (const activity of progress.activities) {
    const raw = activity.message;
    let row: ActivityRow = { ...activity, message: flattenActivityMessage(raw), rawMessages: [raw] };
    const previous = rows[rows.length - 1];
    const title = raw.split(/\r?\n/, 1)[0];
    const total = isPurchase ? raw.match(PERIOD_TOTAL) : null;
    const result = isPurchase ? raw.match(PERIOD_RESULT) : null;
    const period = result?.[1] ?? (isPurchase ? raw.match(SUPPLIED_PERIOD)?.[1] : undefined);
    const canGroupPeriod = period && (!row.state || ["running", "completed", "issues"].includes(row.state));
    const missingMatching = title === MISSING_MATCHING_STAGE && /^Route:/m.test(raw);
    const minimalMatching = title === MINIMAL_MATCHING_STAGE && /^Rows:/m.test(raw);
    if ((title === MATCHING_STAGE && /^GSTIN group:/m.test(raw)) || missingMatching || minimalMatching) {
      periodRun = undefined;
      const matching = matchingActivity(raw, missingMatching, minimalMatching);
      row = { ...row, message: minimalMatching ? MINIMAL_MATCHING_STAGE : missingMatching ? MISSING_MATCHING_STAGE : "Pass 1 · GSTIN matching", matching };
      // The backend can mark an individual group complete. Only the stage marker closes this row.
      if (!matching.complete && row.state === "completed") row.state = null;
      if (previous?.matching && (!previous.state || previous.state === "running")
        && sameMatchingInvocation(previous.matching, matching)) {
        rows.pop();
        row.key = previous.key;
        row.rawMessages = [...previous.rawMessages, raw];
      }
    } else if (canGroupPeriod) {
      if (periodRun && !periodRun.outcomes.has(period) && previous) {
        rows.pop();
        row.key = previous.key;
        row.rawMessages = [...previous.rawMessages, raw];
      } else {
        periodRun = { outcomes: new Map() };
      }
      const [, , outcome, skipped, unsupported] = result ?? [];
      const loadOutcome = outcome && !outcome.startsWith("rows=") ? "unavailable"
        : Number(unsupported) > 0 ? "unsupported"
        : Number(skipped) > 0 ? "skipped"
        : skipped !== undefined ? "warning" : "loaded";
      periodRun.outcomes.set(period, loadOutcome);
      row.message = "Load GSTR-2B";
      row.periods = periodSummary(periodRun);
      if (row.periods.warning || row.state === "issues") row.state = "issues";
      else if (row.state === "completed" && periodRun.total !== periodRun.outcomes.size) row.state = null;
    } else {
      const canStartPeriodRun = !row.state || row.state === "running";
      const sourceTotal = canStartPeriodRun ? total?.[1] : undefined;
      periodRun = sourceTotal === undefined ? undefined : { total: Number(sourceTotal), outcomes: new Map() };
      const engine = raw.match(/^2B Purchase Reco V2: Engine done \| pass1=(\d+) \| pass2=(\d+) \| pass3=(\d+)$/);
      const prepared = raw.match(/^2B Purchase Reco V2: Matching \| purchase_rows=(\d+) \| 2b_rows=(\d+) \| source=/);
      if (engine) {
        row.message = "Matching completed";
        const [pass1, pass2, pass3] = engine.slice(1).map(value => activityNumber.format(Number(value)));
        row.summary = `Pass 1: ${pass1} · Pass 2: ${pass2} · Pass 3 reranked: ${pass3}`;
      } else if (raw === "Building Full Reco, summaries, and unmatched output") {
        row.message = "Preparing reconciliation output";
      } else if (prepared) {
        row.message = "Prepare datasets";
        row.summary = `Books ${activityNumber.format(Number(prepared[1]))} · GSTR-2B ${activityNumber.format(Number(prepared[2]))}`;
      } else if (title === "Pass 1 · Stage A strict matching" && /^Status: complete\r?$/m.test(raw)) {
        row.message = "Strict matching";
        row.compactDetail = raw.match(/^Stage elapsed: ([^\r\n]+)$/m)?.[1];
      }
    }
    if (activity.key === progress.current) current = row.key;
    rows.push(row);
  }
  return { rows, current };
}

export function activityView(progress: WorkflowProgress | null | undefined, messages: readonly string[], currentMessage: string): ActivityView {
  if (progress) return {
    ...reconciliationRows(progress),
    needsAttention: progress.needs_attention,
    monthProgress: progress.month_progress,
  };
  const history = messages.filter(message => flattenActivityMessage(message));
  const current = flattenActivityMessage(currentMessage);
  if (current && flattenActivityMessage(history[history.length - 1] ?? "") !== current) history.push(currentMessage);
  // Legacy facts do not establish success, failure, or upcoming stages.
  return { rows: history.slice(-100).map((raw, index) => ({ key: `message-${index}`, message: flattenActivityMessage(raw), rawMessages: [raw] })),
    current: null, needsAttention: false };
}

export function visibleActivityRows(view: ActivityView, expanded: boolean): ActivityRow[] {
  if (expanded) return view.rows;
  const index = view.rows.findIndex(row => row.key === view.current);
  if (index < 0) return view.rows.slice(-2);
  return view.rows.slice(Math.max(0, index - 1), index + 3);
}
