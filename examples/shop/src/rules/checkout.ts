import type { Order } from "../types";

export function checkoutTax(order: Order): number {
  const base = order.subtotal;
  const region = order.region;
  return Math.round(base * (region === "CN" ? 0.13 : 0.13));
}
