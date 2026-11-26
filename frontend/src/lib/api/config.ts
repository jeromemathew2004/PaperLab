import { apiFetch } from "./client";
import type { ConfigResponse } from "@/lib/types";

export function getConfig() {
  return apiFetch<ConfigResponse>("/v1/config");
}
