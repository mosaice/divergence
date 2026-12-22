import type { Order } from "../types";

export function chainC(order: Order): number {
  return Math.round(order.fee * order.rate);
}
