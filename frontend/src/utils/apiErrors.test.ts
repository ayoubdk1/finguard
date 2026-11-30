import { describe, expect, it } from "vitest";
import { extractProblemMessage, parseHeldTransferResponse } from "./apiErrors";

describe("RFC 7807 and 202 held-transfer helpers", () => {
  it("extracts messages from RFC 7807 Problem Details payloads", () => {
    expect(
      extractProblemMessage({
        type: "https://finguard.local/problems/http-404",
        title: "Not Found",
        status: 404,
        detail: "Account not found",
      }),
    ).toBe("Account not found");

    expect(
      extractProblemMessage({
        type: "https://finguard.local/problems/validation-error",
        title: "Unprocessable Entity",
        status: 422,
        detail: [{ msg: "Field required" }, { msg: "Must be positive" }],
      }),
    ).toBe("Field required; Must be positive");

    expect(extractProblemMessage({ title: "Forbidden", status: 403 })).toBe("Forbidden");
    expect(extractProblemMessage(null, "Fallback error")).toBe("Fallback error");
  });

  it("parses 202 Accepted held transfers and ignores other statuses", () => {
    const held = parseHeldTransferResponse(202, {
      hold_id: "hold-123",
      hold_type: "SANCTIONS",
      reason: "Manual compliance review required",
      amount_cents: 50000,
      currency: "TND",
    });
    expect(held).toEqual({
      status: "HELD",
      hold_id: "hold-123",
      hold_type: "SANCTIONS",
      reason: "Manual compliance review required",
      amount_cents: 50000,
      currency: "TND",
    });

    expect(parseHeldTransferResponse(200, { hold_id: "hold-123" })).toBeNull();
    expect(parseHeldTransferResponse(202, { status: "HELD" })).toBeNull();
  });
});
