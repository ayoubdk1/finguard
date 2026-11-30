const CURRENCY_EXPONENTS: Record<string, number> = {
  BHD: 3,
  IQD: 3,
  JOD: 3,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  TND: 3,
  JPY: 0,
  KRW: 0,
  VND: 0,
  XOF: 0,
  XAF: 0,
};

const RTL_LANG_PREFIXES = new Set(["ar", "he", "fa", "ur"]);

export function getCurrencyExponent(currency: string): number {
  const code = currency.trim().toUpperCase();
  return CURRENCY_EXPONENTS[code] ?? 2;
}

export function formatMinorAmount(
  minorUnits: number,
  currency: string,
  locale = "en-US",
): string {
  const code = currency.trim().toUpperCase();
  const exponent = getCurrencyExponent(code);
  const majorValue = minorUnits / 10 ** exponent;
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: code,
    minimumFractionDigits: exponent,
    maximumFractionDigits: exponent,
  }).format(majorValue);
}

export function getTextDirection(locale: string): "rtl" | "ltr" {
  const baseLang = locale.trim().toLowerCase().split(/[-_]/)[0] ?? "";
  return RTL_LANG_PREFIXES.has(baseLang) ? "rtl" : "ltr";
}

export function applyDocumentDirection(locale: string): "rtl" | "ltr" {
  const dir = getTextDirection(locale);
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.dir = dir;
    document.documentElement.lang = locale;
  }
  return dir;
}
