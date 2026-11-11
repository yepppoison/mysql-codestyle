// Short transient message at the bottom of the page.
let timer = 0;

export function toast(text: string, ms = 2500) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = text;
  el.classList.add("show");
  window.clearTimeout(timer);
  timer = window.setTimeout(() => el.classList.remove("show"), ms);
}
