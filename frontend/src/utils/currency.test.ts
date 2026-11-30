import { describe, expect, it } from "vitest";
import {
  applyDocumentDirection,
  formatMinorAmount,
  getCurrencyExponent,
  getTextDirection,
} from "./currency";

describe("currency and RTL utilities", () => {
  it("resolves ISO-4217 currency exponents", () => {
    expect(getCurrencyExponent("TND")).toBe(3);
    expect(getCurrencyExponent("tnd")).toBe(3);
    expect(getCurrencyExponent("JPY")).toBe(0);
    expect(getCurrencyExponent("USD")).toBe(2);
    expect(getCurrencyExponent("EUR")).toBe(2);
  });

  it("formats minor units using currency-specific decimals", () => {
    expect(formatMinorAmount(12345, "TND", "en-US")).toMatch(/12\.345/);
    expect(formatMinorAmount(1500, "JPY", "en-US")).toMatch(/1,500/);
    expect(formatMinorAmount(12345, "USD", "en-US")).toMatch(/123\.45/);
  });

  it("detects and applies RTL direction for Arabic locales", () => {
    expect(getTextDirection("ar-TN")).toBe("rtl");
    expect(getTextDirection("ar")).toBe("rtl");
    expect(getTextDirection("fr-TN")).toBe("ltr");
    expect(getTextDirection("en-US")).toBe("ltr");

    expect(applyDocumentDirection("ar-TN")).toBe("rtl");
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar-TN");

    expect(applyDocumentDirection("en-US")).toBe("ltr");
    expect(document.documentElement.dir).toBe("ltr");
  });
});
