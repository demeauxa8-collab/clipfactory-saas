import * as React from "react";

/** Whether the window answers a media query. The server cannot know: false until the page is awake. */
export function useMedia(query: string) {
  const subscribe = React.useCallback(
    (changed: () => void) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", changed);
      return () => media.removeEventListener("change", changed);
    },
    [query],
  );
  return React.useSyncExternalStore(subscribe, () => window.matchMedia(query).matches, () => false);
}
