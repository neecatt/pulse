import { useCallback, useLayoutEffect, useRef, useState } from "react";

/** How close to the bottom (px) still counts as "following along". */
const SLACK = 80;

/**
 * Keep a scrolling element at its bottom as content arrives, like a chat: it
 * follows new text unless the reader scrolled up, and follows again once they
 * scroll back down, including when the element is resized. ``follow()`` pins it
 * again, e.g. after sending a message.
 */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const ref = useRef<T>(null);
  const pinned = useRef(true);
  // The same as `pinned`, as state for what renders differently while scrolled up;
  // it changes only when the reader crosses the line, not on every scroll.
  const [atBottom, setAtBottom] = useState(true);

  const onScroll = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < SLACK;
    setAtBottom(pinned.current);
  }, []);

  const follow = useCallback(() => {
    pinned.current = true;
    setAtBottom(true);
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);

  useLayoutEffect(() => {
    const el = ref.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [content]);

  // Stay pinned when the element itself shrinks or grows: the phone keyboard
  // opening, or the prompt box growing a line, would otherwise cover the newest text.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (pinned.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return { ref, onScroll, follow, atBottom };
}
