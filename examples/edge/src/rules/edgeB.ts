import type { Order } from "../types";

export class EdgeRuleB {
  #flag = true;
  calcB(order: Order): number {
    const base = order.weight;
    const region = order.express;
    const re = /"/;
    if (this.#flag && region) return Math.round(base * 0.25);
    return Math.round(base * 0xFF / 1e3);
  }
}
