import type { CommandMatchKind, CommandMode, RankedCommand, WorkspaceCommand } from "./commandTypes";

function normalize(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function scoreCandidate(query: string, candidate: string): { score: number; matchKind: CommandMatchKind } | null {
  if (!query || !candidate) {
    return null;
  }

  if (candidate === query) {
    return { score: 400, matchKind: "exact" };
  }
  if (candidate.startsWith(query)) {
    return { score: 300, matchKind: "prefix" };
  }

  const queryTokens = query.split(" ");
  const candidateTokens = candidate.split(" ");
  const tokenPrefixMatch = queryTokens.every((queryToken) =>
    candidateTokens.some((candidateToken) => candidateToken.startsWith(queryToken)),
  );

  if (tokenPrefixMatch) {
    return { score: 220, matchKind: "token" };
  }

  const tokenContainsMatch = queryTokens.every((queryToken) => candidate.includes(queryToken));
  if (tokenContainsMatch) {
    return { score: 160, matchKind: "contains" };
  }

  return null;
}

export function getCommandMode(rawQuery: string): CommandMode {
  return rawQuery.trim().startsWith("/") ? "navigate" : "actions";
}

export function getCommandSearchTerm(rawQuery: string): string {
  const trimmed = rawQuery.trim();
  return getCommandMode(trimmed) === "navigate" ? normalize(trimmed.replace(/^\//, "")) : normalize(trimmed);
}

export function searchCommands(commands: WorkspaceCommand[], rawQuery: string): RankedCommand[] {
  const mode = getCommandMode(rawQuery);
  const query = getCommandSearchTerm(rawQuery);
  const filtered = commands.filter((command) => command.mode === mode);

  if (!query) {
    return filtered.map((command, index) => ({
      command,
      score: 100 - index,
      matchKind: "contains" as const,
    }));
  }

  const ranked = filtered
    .map((command) => {
      const candidates = [command.label, ...command.aliases].map(normalize);
      let best: { score: number; matchKind: CommandMatchKind } | null = null;

      for (const candidate of candidates) {
        const next = scoreCandidate(query, candidate);
        if (!next) {
          continue;
        }
        if (!best || next.score > best.score) {
          best = next;
        }
      }

      if (!best) {
        return null;
      }

      return {
        command,
        score: best.score,
        matchKind: best.matchKind,
      };
    })
    .filter((entry): entry is RankedCommand => Boolean(entry));

  return ranked.sort((left, right) => {
    if (right.score !== left.score) {
      return right.score - left.score;
    }
    if (left.command.group !== right.command.group) {
      return left.command.group.localeCompare(right.command.group);
    }
    return left.command.label.localeCompare(right.command.label);
  });
}
