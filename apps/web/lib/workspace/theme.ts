// The themes of the signed-in app. Their colours are in app/workspace-themes.css.

/** In the order they are offered. */
export const APP_THEMES = ["blanc", "encre", "petrole", "montage"] as const;
export type AppTheme = (typeof APP_THEMES)[number];
export const DEFAULT_THEME: AppTheme = "blanc";

/** Colour of the browser's own bar: --color-surface of each theme, the top bar's ground. */
export const BROWSER_BAR: Record<AppTheme, string> = {
  blanc: "#ffffff",
  encre: "#ffffff",
  petrole: "#ffffff",
  montage: "#2c2d31",
};

export function isAppTheme(value: unknown): value is AppTheme {
  return APP_THEMES.includes(value as AppTheme);
}

/** The account's choice, kept so the first picture is right even if the database is slow to know. */
export const THEME_COOKIE = "cf_app_theme";

/**
 * `pending`: the account does not have this choice yet, it wins until it does.
 * The owner keeps a shared browser from handing one account's theme to another.
 */
export type ThemeCookie = { theme: AppTheme; pending: boolean };

export function writeThemeCookie(owner: string, { theme, pending }: ThemeCookie): string {
  return `${theme}.${owner}${pending ? ".pending" : ""}`;
}

export function readThemeCookie(value: string | undefined, owner: string): ThemeCookie | null {
  const [theme, cookieOwner, pending, ...rest] = (value ?? "").split(".");
  if (!isAppTheme(theme) || cookieOwner !== owner || rest.length) return null;
  if (pending !== undefined && pending !== "pending") return null;
  return { theme, pending: pending === "pending" };
}

/**
 * What the profile says: a theme, null when nobody chose yet (or the column is
 * not there yet), undefined when it could not be read.
 */
export type StoredTheme = AppTheme | null | undefined;

export type ResolvedTheme = {
  theme: AppTheme;
  ask: boolean;
  pending: boolean;
  /** False when `theme` is only a stand-in: it must not be remembered as a choice. */
  known: boolean;
};

export function resolveTheme(
  stored: StoredTheme,
  cookie: ThemeCookie | null,
): ResolvedTheme {
  const pending = cookie?.pending ?? false;
  return {
    theme: (pending ? cookie?.theme : undefined) ?? stored ?? cookie?.theme ?? DEFAULT_THEME,
    // Never ask on a failed read: this account may have answered long ago.
    ask: stored === null && cookie === null,
    pending,
    known: stored !== undefined || cookie !== null,
  };
}
