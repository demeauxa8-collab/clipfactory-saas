"use client";

import * as React from "react";

/** Says that React has the page, for the taps made before that: see `lib/workspace/early-taps`. */
export function Awake() {
  React.useLayoutEffect(() => window.__awake?.(), []);
  return null;
}
