/** Light/dark theme (spec N6): follows the device unless toggled; the toggle is stored. */
export type Theme = "light" | "dark";

const STORAGE_KEY = "wijv_frost.theme";

export function storedTheme(): Theme | null {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null; // storage blocked (private mode, iframe policy)
  }
}

export function storeTheme(theme: Theme): void {
  try {
    localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Not persisted; the toggle still works for this page view.
  }
}

export function deviceTheme(): Theme {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
