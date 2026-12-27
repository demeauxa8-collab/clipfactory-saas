"use client";

// A filled brief beside four extracts. Touch an extract: the line of the brief
// that decides lights up. Hand-written: the libraries have form and checklist
// blocks, none where one list explains the other. Buttons and lists only.

import { Check, X } from "lucide-react";
import { useState } from "react";

import type { BriefDemoCopy } from "@/content/article";

import s from "./brief-demo.module.css";
import { CopyButton } from "./copy-button";
import { Stage } from "./stage";

export function BriefDemo({ copy }: { copy: BriefDemoCopy }) {
  const [open, setOpen] = useState(0);
  const take = copy.takes[open]!;
  const decides = copy.lines.find((line) => line.id === take.line)!;

  return (
    <Stage title={copy.title} label={copy.label} controls={<CopyButton text={copy.blank} labels={copy.copy} />}>
      <div className={s.table}>
        <div className={s.takes}>
          <h3>{copy.takesTitle}</h3>
          <ul>
            {copy.takes.map((item, i) => (
              <li key={item.text}>
                <button type="button" aria-pressed={i === open} onClick={() => setOpen(i)}>
                  <q>{item.text}</q>
                  <span data-ok={item.ok}>
                    {item.ok ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
                    {item.ok ? copy.accepted : copy.refused}
                  </span>
                </button>
                {/* On a phone the brief is off screen: the line that decides comes to the extract. */}
                {i === open ? (
                  <p className={s.near} role="status">
                    <span>{decides.label}</span>
                    {item.verdict}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
        <div className={s.brief}>
          <h3>{copy.briefTitle}</h3>
          <dl>
            {copy.lines.map((line) => (
              <div key={line.id} data-decides={line.id === take.line || undefined} data-ok={take.ok}>
                <dt>{line.label}</dt>
                <dd>
                  {line.text}
                  {line.id === take.line ? <strong role="status">{take.verdict}</strong> : null}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </Stage>
  );
}
