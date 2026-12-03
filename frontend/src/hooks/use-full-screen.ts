import { type CSSProperties, useEffect, useState } from "react";

/** Below this width the chat takes over the whole screen (Tailwind's `lg`). */
const QUERY = "(max-width: 1023.98px)";

/**
 * For a view that fills the phone screen: the visible area's top and height,
 * which shrink when the on-screen keyboard opens (iOS keeps the layout
 * viewport, so `100dvh` would hide the composer behind the keyboard), and
 * the page behind it stops scrolling while it's open.
 */
export function useFullScreen() {
  const [box, setBox] = useState(measure);
  useEffect(() => {
    const viewport = window.visualViewport;
    const update = () => setBox(measure());
    viewport?.addEventListener("resize", update);
    viewport?.addEventListener("scroll", update);
    const small = window.matchMedia(QUERY);
    const root = document.documentElement;
    const lock = () => {
      root.style.overflow = small.matches ? "hidden" : "";
    };
    lock();
    small.addEventListener("change", lock);
    return () => {
      viewport?.removeEventListener("resize", update);
      viewport?.removeEventListener("scroll", update);
      small.removeEventListener("change", lock);
      root.style.overflow = "";
    };
  }, []);
  return { "--vv-top": `${box.top}px`, "--vv-height": `${box.height}px` } as CSSProperties;
}

function measure() {
  const viewport = window.visualViewport;
  return viewport
    ? { top: viewport.offsetTop, height: viewport.height }
    : { top: 0, height: window.innerHeight };
}
