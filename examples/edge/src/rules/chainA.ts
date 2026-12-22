import type { Order } from "../types";

export function chainA(order: Order): number {
  return Math.round(order.quota * order.limit);
}
