export interface Order {
  subtotal: number;
  region: "CN" | "US";
  weight: number;
  express: boolean;
}
