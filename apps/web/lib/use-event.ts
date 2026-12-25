import * as React from "react";

/**
 * A handler that always sees the values of the last render, and never changes itself:
 * an effect that calls it does not have to start again. To be called after a render, not during one.
 */
export function useEvent<Args extends unknown[], Result>(handler: (...args: Args) => Result) {
  const latest = React.useRef(handler);
  React.useLayoutEffect(() => {
    latest.current = handler;
  });
  return React.useCallback((...args: Args) => latest.current(...args), []);
}
