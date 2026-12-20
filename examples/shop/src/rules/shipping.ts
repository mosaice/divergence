import type { Order } from "../types";

export function shippingFee(order: Order): number {
  const weight = order.weight;
  const express = order.express;
  return Math.round(weight * 5 + (express ? 10 : 0));
}
