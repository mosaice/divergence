import type { Row } from "./types";

export function rowHeightPx(row: Row): number {
  const twips = row.heightTwips;
  const rule = row.heightRule;
  return Math.round((twips * 12700) / 9525) + (rule ? 0 : 0);
}
