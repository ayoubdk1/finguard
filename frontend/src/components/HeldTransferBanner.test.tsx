import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HeldTransferBanner } from "./HeldTransferBanner";

describe("HeldTransferBanner", () => {
  it("renders hold reference, formatted TND amount, and reason", () => {
    const onDismiss = vi.fn();
    render(
      <HeldTransferBanner
        hold={{
          status: "HELD",
          hold_id: "hold-abc-99",
          hold_type: "FRAUD",
          reason: "Velocity threshold exceeded",
          amount_cents: 12500,
          currency: "TND",
        }}
        onDismiss={onDismiss}
      />,
    );

    const banner = screen.getByRole("status");
    expect(banner.textContent).toContain("Transfer held for review (FRAUD)");
    expect(banner.textContent).toContain("hold-abc-99");
    expect(banner.textContent).toMatch(/12\.500/);
    expect(banner.textContent).toContain("Velocity threshold exceeded");

    screen.getByRole("button", { name: "Dismiss" }).click();
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});
