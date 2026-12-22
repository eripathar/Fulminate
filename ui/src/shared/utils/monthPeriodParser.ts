const MONTH_NAME_MAP: Record<string, number> = {
  jan: 1,
  january: 1,
  feb: 2,
  february: 2,
  mar: 3,
  march: 3,
  apr: 4,
  april: 4,
  may: 5,
  jun: 6,
  june: 6,
  jul: 7,
  july: 7,
  aug: 8,
  august: 8,
  sep: 9,
  sept: 9,
  september: 9,
  oct: 10,
  october: 10,
  nov: 11,
  november: 11,
  dec: 12,
  december: 12,
};

const PREFIX_MONTH_ALIASES: Record<string, number> = {
  a: 4,
  ap: 4,
  au: 8,
  f: 2,
  fe: 2,
  j: 1,
  ja: 1,
  jl: 7,
  jn: 6,
  ju: 6,
  m: 3,
  ma: 3,
  mr: 3,
  my: 5,
  n: 11,
  no: 11,
  o: 10,
  oc: 10,
  s: 9,
  se: 9,
  d: 12,
  de: 12,
};

const DISPLAY_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;
const SEPARATOR_CLASS = "[\\s.,/\\-]+";

export type ParsedMonthPeriod = {
  month: number;
  year: number;
  normalized: string;
};

export type ParsedFiscalYearRange = {
  fromValue: string;
  toValue: string;
};

function normalizeFallbackYear(yearToken?: string | number | null): number | null {
  if (yearToken === null || yearToken === undefined) {
    return null;
  }
  if (typeof yearToken === "number") {
    return Number.isInteger(yearToken) ? yearToken : null;
  }
  return normalizeYear(yearToken);
}

function normalizeYear(yearToken: string): number | null {
  const digits = yearToken.trim();
  if (!/^\d{2}(\d{2})?$/.test(digits)) {
    return null;
  }
  if (digits.length === 4) {
    return Number(digits);
  }
  return 2000 + Number(digits);
}

function normalizeFiscalYear(yearToken: string): number | null {
  const year = normalizeYear(yearToken);
  return year !== null && year >= 2000 && year <= 2099 ? year : null;
}

function buildParsedMonthPeriod(month: number, year: number): ParsedMonthPeriod | null {
  if (!Number.isInteger(month) || month < 1 || month > 12 || !Number.isInteger(year)) {
    return null;
  }
  return {
    month,
    year,
    normalized: `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}`,
  };
}

function resolveMonthToken(token: string): number | null {
  const normalized = token.trim().toLowerCase();
  if (!normalized) {
    return null;
  }

  const exactMonth = MONTH_NAME_MAP[normalized];
  if (exactMonth) {
    return exactMonth;
  }

  const exactAlias = PREFIX_MONTH_ALIASES[normalized];
  if (exactAlias) {
    return exactAlias;
  }

  const prefixMatches = Object.entries(MONTH_NAME_MAP)
    .filter(([key]) => key.startsWith(normalized))
    .map(([, month]) => month);
  if (prefixMatches.length > 0) {
    return Math.min(...prefixMatches);
  }

  return null;
}

export function fallbackYearFromPeriodValue(value?: string | number | null): number | null {
  if (value === null || value === undefined) {
    return null;
  }
  if (typeof value === "number") {
    return normalizeFallbackYear(value);
  }

  const token = value.trim();
  if (/^\d{4}-\d{2}$/.test(token)) {
    return Number(token.slice(0, 4));
  }
  if (/^\d{6}$/.test(token)) {
    return Number(token.slice(2, 6));
  }
  return normalizeFallbackYear(token);
}

export function parseMonthPeriodInput(value: string, fallbackYear?: string | number | null): ParsedMonthPeriod | null {
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }

  const normalized = trimmed.replace(/\u2019/g, "'").replace(/\s+/g, " ").trim();
  const resolvedFallbackYear = normalizeFallbackYear(fallbackYear);

  const isoMatch = /^(\d{4})-(\d{2})$/.exec(normalized);
  if (isoMatch) {
    return buildParsedMonthPeriod(Number(isoMatch[2]), Number(isoMatch[1]));
  }

  const namedMonthMatch = /^([a-zA-Z]{1,9})[\s.,/\-']*(\d{2}|\d{4})$/i.exec(normalized);
  if (namedMonthMatch) {
    const month = resolveMonthToken(namedMonthMatch[1]);
    const year = normalizeYear(namedMonthMatch[2]);
    if (!month || !year) {
      return null;
    }
    return buildParsedMonthPeriod(month, year);
  }

  const bareMonthMatch = /^([a-zA-Z]{1,9})$/i.exec(normalized);
  if (bareMonthMatch && resolvedFallbackYear) {
    const month = resolveMonthToken(bareMonthMatch[1]);
    if (!month) {
      return null;
    }
    return buildParsedMonthPeriod(month, resolvedFallbackYear);
  }

  const monthYearMatch = new RegExp(`^(\\d{1,2})${SEPARATOR_CLASS}(\\d{2}|\\d{4})$`).exec(normalized);
  if (monthYearMatch) {
    const month = Number(monthYearMatch[1]);
    const year = normalizeYear(monthYearMatch[2]);
    if (!year) {
      return null;
    }
    return buildParsedMonthPeriod(month, year);
  }

  const yearMonthMatch = new RegExp(`^(\\d{4})${SEPARATOR_CLASS}(\\d{1,2})$`).exec(normalized);
  if (yearMonthMatch) {
    return buildParsedMonthPeriod(Number(yearMonthMatch[2]), Number(yearMonthMatch[1]));
  }

  const compactMonthYearMatch = /^(\d{2})(\d{4})$/.exec(normalized);
  if (compactMonthYearMatch) {
    return buildParsedMonthPeriod(Number(compactMonthYearMatch[1]), Number(compactMonthYearMatch[2]));
  }

  const compactShortMonthYearMatch = /^(\d{2})(\d{2})$/.exec(normalized);
  if (compactShortMonthYearMatch) {
    const year = normalizeYear(compactShortMonthYearMatch[2]);
    if (!year) {
      return null;
    }
    return buildParsedMonthPeriod(Number(compactShortMonthYearMatch[1]), year);
  }

  return null;
}

export function formatNormalizedMonthPeriod(value: string): string {
  const parsed = parseMonthPeriodInput(value);
  if (!parsed) {
    return value;
  }
  return `${DISPLAY_MONTHS[parsed.month - 1]}-${parsed.year}`;
}

export function parseNormalizedMonthInput(value: string, fallbackValue?: string | number | null): string | null {
  return parseMonthPeriodInput(value, fallbackYearFromPeriodValue(fallbackValue))?.normalized ?? null;
}

export function isFiscalYearRangeInput(value: string): boolean {
  const normalized = value.trim();
  const hyphenatedMatch = /^(\d{2}|\d{4})-(\d{2}|\d{4})$/.exec(normalized);
  if (hyphenatedMatch) {
    return hyphenatedMatch[1].length === 4 || Number(hyphenatedMatch[1]) > 12;
  }

  const compactMatch = /^(\d{2})(\d{2})$/.exec(normalized);
  return Boolean(compactMatch && Number(compactMatch[1]) > 12);
}

export function parseFiscalYearRangeInput(value: string): ParsedFiscalYearRange | null {
  const normalized = value.trim();
  let firstYearToken: string;
  let secondYearToken: string;

  const hyphenatedMatch = /^(\d{2}|\d{4})-(\d{2}|\d{4})$/.exec(normalized);
  if (hyphenatedMatch) {
    if (hyphenatedMatch[1].length === 2 && Number(hyphenatedMatch[1]) <= 12) {
      return null;
    }
    [, firstYearToken, secondYearToken] = hyphenatedMatch;
  } else {
    const compactMatch = /^(\d{2})(\d{2})$/.exec(normalized);
    if (!compactMatch || Number(compactMatch[1]) <= 12) {
      return null;
    }
    [, firstYearToken, secondYearToken] = compactMatch;
  }

  const firstYear = normalizeFiscalYear(firstYearToken);
  const secondYear = normalizeFiscalYear(secondYearToken);
  if (firstYear === null || secondYear === null || secondYear <= firstYear) {
    return null;
  }

  return {
    fromValue: `${firstYear}-04`,
    toValue: `${secondYear}-03`,
  };
}

export function compactPeriodFromInput(value: string, fallbackValue?: string | number | null): string | null {
  const parsed = parseMonthPeriodInput(value, fallbackYearFromPeriodValue(fallbackValue));
  if (!parsed) {
    return null;
  }
  return `${String(parsed.month).padStart(2, "0")}${parsed.year}`;
}

export function compactPeriodFromNormalizedMonth(value: string, fallbackValue?: string | number | null): string | null {
  return compactPeriodFromInput(value, fallbackValue);
}

export function normalizedMonthFromCompactPeriod(value: string): string | null {
  const trimmed = value.trim();
  if (!/^\d{6}$/.test(trimmed)) {
    return null;
  }
  const month = Number(trimmed.slice(0, 2));
  const year = Number(trimmed.slice(2, 6));
  const parsed = buildParsedMonthPeriod(month, year);
  return parsed?.normalized ?? null;
}

export function formatCompactPeriodDisplay(value: string): string {
  const normalized = normalizedMonthFromCompactPeriod(value);
  if (!normalized) {
    return value;
  }
  return formatNormalizedMonthPeriod(normalized);
}

export function formatGstPeriodDisplay(value: string): string {
  const parsed = parseMonthPeriodInput(value);
  if (!parsed) {
    return value;
  }
  return `${DISPLAY_MONTHS[parsed.month - 1]} ${parsed.year}`;
}

export function formatGstPeriodSegments(values: string[]): string {
  const parsed = values
    .map((value) => ({ value, parsed: parseMonthPeriodInput(value) }))
    .filter((item): item is { value: string; parsed: ParsedMonthPeriod } => Boolean(item.parsed))
    .sort((left, right) => (
      left.parsed.year - right.parsed.year || left.parsed.month - right.parsed.month
    ));
  const unique = parsed.filter((item, index) => (
    index === 0 || item.parsed.normalized !== parsed[index - 1].parsed.normalized
  ));
  const segments: Array<typeof unique> = [];
  for (const item of unique) {
    const segment = segments[segments.length - 1];
    const previous = segment?.[segment.length - 1];
    const previousIndex = previous ? previous.parsed.year * 12 + previous.parsed.month : -1;
    const currentIndex = item.parsed.year * 12 + item.parsed.month;
    if (segment && currentIndex === previousIndex + 1) {
      segment.push(item);
    } else {
      segments.push([item]);
    }
  }
  const formatted = segments.map((segment) => {
    const labels = segment.map((item) => formatGstPeriodDisplay(item.value));
    return labels.length >= 3 ? `${labels[0]} to ${labels[labels.length - 1]}` : labels.join(", ");
  });
  const unparsed = values.filter((value) => !parseMonthPeriodInput(value));
  return [...formatted, ...unparsed].join(", ");
}
