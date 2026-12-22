export interface Order {
  subtotal: number;
  region: "CN" | "US";
  weight: number;
  express: boolean;
  quota: number;
  limit: number;
  fee: number;
  rate: number;
}
