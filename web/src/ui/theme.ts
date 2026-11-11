// Light / dark / system theme switch. Only the preference is remembered (never the SQL text).
export type Theme = "system" | "light" | "dark";

const KEY = "codestyle-theme";
const ORDER: Theme[] = ["system", "light", "dark"];
const LABELS: Record<Theme, string> = { system: "как в системе", light: "светлая", dark: "темная" };

function read(): Theme {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

function apply(theme: Theme, button: HTMLButtonElement) {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  button.dataset.theme = theme;
  button.title = `Тема: ${LABELS[theme]} (нажмите, чтобы переключить)`;
}

export function initTheme(button: HTMLButtonElement) {
  let theme = read();
  apply(theme, button);
  button.addEventListener("click", () => {
    theme = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];
    apply(theme, button);
    try {
      if (theme === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, theme);
    } catch {
      /* private mode: the choice lives until reload */
    }
  });
}
