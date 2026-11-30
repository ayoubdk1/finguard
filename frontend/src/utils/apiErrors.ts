export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  detail?: unknown;
  instance?: string;
  request_id?: string;
}

export interface HeldTransferPayload {
  status: "HELD";
  hold_id: string;
  hold_type?: string;
  reason?: string;
  amount_cents?: number;
  currency?: string;
}

export function extractProblemMessage(
  payload: unknown,
  fallback = "Request failed",
): string {
  if (typeof payload === "string" && payload.trim().length > 0) {
    return payload.trim();
  }
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  const problem = payload as ProblemDetails;
  if (typeof problem.detail === "string" && problem.detail.trim().length > 0) {
    return problem.detail.trim();
  }
  if (Array.isArray(problem.detail) && problem.detail.length > 0) {
    const messages = problem.detail
      .map((item) => {
        if (item && typeof item === "object" && "msg" in item) {
          const msg = (item as { msg?: unknown }).msg;
          return typeof msg === "string" ? msg : "";
        }
        return typeof item === "string" ? item : "";
      })
      .filter((m) => m.length > 0);
    if (messages.length > 0) {
      return messages.join("; ");
    }
  }
  if (typeof problem.title === "string" && problem.title.trim().length > 0) {
    return problem.title.trim();
  }
  return fallback;
}

export function parseHeldTransferResponse(
  httpStatus: number,
  payload: unknown,
): HeldTransferPayload | null {
  if (httpStatus !== 202 || !payload || typeof payload !== "object") {
    return null;
  }
  const obj = payload as Record<string, unknown>;
  const holdId =
    typeof obj.hold_id === "string"
      ? obj.hold_id
      : typeof obj.id === "string"
        ? obj.id
        : "";
  if (!holdId) {
    return null;
  }
  return {
    status: "HELD",
    hold_id: holdId,
    hold_type: typeof obj.hold_type === "string" ? obj.hold_type : undefined,
    reason: typeof obj.reason === "string" ? obj.reason : undefined,
    amount_cents: typeof obj.amount_cents === "number" ? obj.amount_cents : undefined,
    currency: typeof obj.currency === "string" ? obj.currency : undefined,
  };
}
