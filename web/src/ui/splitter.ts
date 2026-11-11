// Draggable divider between the editor and the results panel (desktop layout only).
const KEY = "codestyle-results-width";
const MIN = 280;

export function initSplitter(handle: HTMLElement, layout: HTMLElement) {
  const setWidth = (px: number) => {
    const max = Math.max(MIN, layout.clientWidth - 420);
    const w = Math.round(Math.min(max, Math.max(MIN, px)));
    layout.style.setProperty("--results-w", `${w}px`);
    return w;
  };
  try {
    const saved = Number(localStorage.getItem(KEY));
    if (saved > 0) setWidth(saved);
  } catch {
    /* ignore */
  }
  const remember = (w: number) => {
    try {
      localStorage.setItem(KEY, String(w));
    } catch {
      /* ignore */
    }
  };

  handle.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    handle.classList.add("active");
    document.body.classList.add("resizing");
    let width = 0;
    const move = (ev: PointerEvent) => {
      width = setWidth(layout.getBoundingClientRect().right - ev.clientX - handle.offsetWidth / 2);
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      handle.classList.remove("active");
      document.body.classList.remove("resizing");
      if (width) remember(width);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  });
  handle.addEventListener("keydown", e => {
    const step = e.key === "ArrowLeft" ? 24 : e.key === "ArrowRight" ? -24 : 0;
    if (!step) return;
    e.preventDefault();
    const current = parseFloat(getComputedStyle(layout).getPropertyValue("--results-w")) || 400;
    remember(setWidth(current + step));
  });
  handle.addEventListener("dblclick", () => {
    layout.style.removeProperty("--results-w");
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* ignore */
    }
  });
}
