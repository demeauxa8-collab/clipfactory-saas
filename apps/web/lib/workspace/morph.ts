// The ruler of a clip in the table and the strip of its own page are the same
// object at two sizes. Leaving one records where it was on screen; the other
// starts from there. Nothing plays on a direct visit or with reduced motion.

const MAX_AGE_MS = 1500;
let left: { clipId: string; rect: DOMRect; at: number } | null = null;

export function leaveFrom(clipId: string, element: Element | null | undefined) {
  left = element
    ? { clipId, rect: element.getBoundingClientRect(), at: performance.now() }
    : null;
}

export function arriveAt(clipId: string, element: HTMLElement | null) {
  const from = left;
  if (!element || from?.clipId !== clipId) return;
  left = null;
  if (performance.now() - from.at > MAX_AGE_MS) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const to = element.getBoundingClientRect();
  if (!to.width || !to.height || !from.rect.width) return;
  element.animate(
    [
      {
        transformOrigin: "0 0",
        transform: `translate(${from.rect.left - to.left}px, ${from.rect.top - to.top}px) scale(${from.rect.width / to.width}, ${from.rect.height / to.height})`,
      },
      { transformOrigin: "0 0", transform: "none" },
    ],
    { duration: 340, easing: "cubic-bezier(0.32, 0.72, 0, 1)" },
  );
}
