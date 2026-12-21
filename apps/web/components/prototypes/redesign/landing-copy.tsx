"use client";

import * as React from "react";

import type { LandingCopy } from "@/content";

const LandingCopyContext = React.createContext<LandingCopy | null>(null);

export function LandingCopyProvider({
  copy,
  children,
}: {
  copy: LandingCopy;
  children: React.ReactNode;
}) {
  return (
    <LandingCopyContext.Provider value={copy}>
      {children}
    </LandingCopyContext.Provider>
  );
}

export function useLandingCopy(): LandingCopy {
  const copy = React.useContext(LandingCopyContext);
  if (!copy) {
    throw new Error("useLandingCopy must be used inside <LandingCopyProvider>.");
  }
  return copy;
}
