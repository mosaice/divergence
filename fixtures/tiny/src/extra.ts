import type { Row } from "./types";

// 另一处同名顶层定义，但读的是另一批字段（只参与 samename，不参与 fieldset）
export function rowHeightPx(row: Row): number {
  return row.heightTwips;
}
