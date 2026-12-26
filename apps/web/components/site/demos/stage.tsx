// The panel every demo sits in: what to do on the left, ready-made examples on the right.

import type { ReactNode } from "react";

import s from "./stage.module.css";

export function Stage({ title, label, controls, children }: { title: string; label: string; controls?: ReactNode; children: ReactNode }) {
  return (
    <section className={s.stage} aria-label={title}>
      <header className={s.bar}>
        <div>
          <h2 className={s.title}>{title}</h2>
          <p className={s.label}>{label}</p>
        </div>
        {controls}
      </header>
      {children}
    </section>
  );
}
