/** Minimal i18n: English now, keys ready for Hindi. Missing keys in another locale fall back to English. */
export type Locale = "en" | "hi";
export type Messages<K extends string> = { en: Record<K, string>; hi?: Partial<Record<K, string>> };

export function pickLocale(search = "", navLang = "en"): Locale {
  const q = new URLSearchParams(search).get("lang");
  const v = (q ?? navLang).toLowerCase();
  return v.startsWith("hi") ? "hi" : "en";
}

export function createT<K extends string>(messages: Messages<K>, locale: Locale = "en") {
  return (key: K, params: Record<string, string | number> = {}): string => {
    const raw = (locale === "hi" ? messages.hi?.[key] : undefined) ?? messages.en[key];
    return raw.replace(/\{(\w+)\}/g, (_m, name: string) => String(params[name] ?? `{${name}}`));
  };
}
