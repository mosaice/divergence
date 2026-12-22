import type { Order } from "../types";

export function localA(order: Order): number {
  const base = order.subtotal;
  const region = order.region;
  return Math.round(base * (region === "CN" ? 0.13 : 0.08));
}

export function localB(order: Order): number {
  const base = order.subtotal;
  const region = order.region;
  return Math.round(base * (region === "CN" ? 0.13 : 0.15));
}

export function localC(order: Order): number {
  const base = order.subtotal;
  const region = order.region;
  return Math.round(base * (region === "CN" ? 0.13 : 0.11));
}
