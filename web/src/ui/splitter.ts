// Draggable divider between the editor and the results panel (desktop layout only).
const KEY = "codestyle-results-width";
const MIN = 280;
// The same space for the editor and handle as in .layout's grid template.
const RESERVED = 448;

export function initSplitter(handle: HTMLElement, layout: HTMLElement) {
  const pane = layout.querySelector<HTMLElement>(".results-pane")!;
  pane.id ||= "results-pane";
  const maxWidth = () => Math.max(MIN, layout.clientWidth - RESERVED);
  const updateValue = () => {
    if (!handle.offsetWidth) return;
    const width = pane.offsetWidth;
    handle.setAttribute("aria-valuemax", String(maxWidth()));
    handle.setAttribute("aria-valuenow", String(width));
    handle.setAttribute("aria-valuetext", `${width} пикс.`);
  };
  handle.setAttribute("aria-controls", pane.id);
  handle.setAttribute("aria-valuemin", String(MIN));
  const observer = new ResizeObserver(updateValue);
  observer.observe(layout);
  observer.observe(pane);
  const setWidth = (px: number) => {
    const w = Math.round(Math.min(maxWidth(), Math.max(MIN, px)));
    layout.style.setProperty("--results-w", `${w}px`);
    return w;
  };
  try {
    const saved = Number(localStorage.getItem(KEY));
    if (saved > 0 && Number.isFinite(saved)) layout.style.setProperty("--results-w", `${saved}px`);
  } catch {
    /* ignore */
  }
  updateValue();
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
    let next: number;
    switch (e.key) {
      case "ArrowLeft": next = pane.offsetWidth + 24; break;
      case "ArrowRight": next = pane.offsetWidth - 24; break;
      case "Home": next = MIN; break;
      case "End": next = maxWidth(); break;
      default: return;
    }
    e.preventDefault();
    remember(setWidth(next));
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
