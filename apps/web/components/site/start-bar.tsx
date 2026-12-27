"use client";

// On a phone, the action stays at hand once it has left the screen. It steps aside for anything marked
// `data-start`: the field itself, the plans and their buttons, the foot of the page.
// After @ecommerceui/sticky-mobile-cta-01.

import type { Route } from "next";
import Link from "next/link";
import * as React from "react";

import { START_URL } from "@/content/pages";

import s from "./start-bar.module.css";
import type { StartCopy } from "./start-form";

export function StartBar({ copy }: { copy: StartCopy }) {
  const [shown, setShown] = React.useState(false);

  React.useEffect(() => {
    const onScreen = new Set<Element>();
    const observer = new IntersectionObserver((entries) => {
      for (const { target, isIntersecting } of entries) {
        if (isIntersecting) onScreen.add(target);
        else onScreen.delete(target);
      }
      setShown(onScreen.size === 0);
    });
    for (const element of document.querySelectorAll("[data-start]")) observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <div className={s.bar} data-shown={shown ? "" : undefined} inert={!shown}>
      <p>{copy.offer}</p>
      <Link href={START_URL as Route}>{copy.button}</Link>
    </div>
  );
}
