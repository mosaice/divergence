import type { Order } from "../types";

export function chainB(order: Order): number {
  return Math.round(order.quota * order.limit + order.fee * order.rate);
}
