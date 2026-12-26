"use client";

// The contents list that follows the reading. Mechanics from KokonutUI's Scroll
// Index (MIT): each section is ahead, current or passed, one mark moves with the
// page, the current entry carries aria-current. Its drag-to-scrub rail and its
// scroll animation are left out: entries stay real links, readable by anyone and
// by search engines, and the page scrolls the way the reader's browser does.

import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import s from "./article-page.module.css";

/** A section counts as being read once its title has passed this far down the screen. */
const READING_LINE = 0.3;

export function ReadingIndex({ label, sections }: { label: string; sections: { id: string; title: string }[] }) {
  const [current, setCurrent] = useState(-1);
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  const [mark, setMark] = useState({ top: 0, height: 0 });

  useEffect(() => {
    let frame = 0;
    const read = () => {
      frame = 0;
      const line = window.innerHeight * READING_LINE;
      let now = -1;
      sections.forEach((section, i) => {
        const top = document.getElementById(section.id)?.getBoundingClientRect().top;
        if (top !== undefined && top <= line) now = i;
      });
      setCurrent(now);
    };
    const onScroll = () => {
      frame ||= requestAnimationFrame(read);
    };
    read();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [sections]);

  useEffect(() => {
    const entry = list.current?.children[Math.max(0, current)] as HTMLElement | undefined;
    if (entry) setMark({ top: entry.offsetTop, height: entry.offsetHeight });
  }, [current]);

  return (
    <nav className={s.toc} aria-label={label} data-open={open || undefined}>
      <button type="button" className={s.tocToggle} aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}
        <ChevronDown aria-hidden="true" />
      </button>
      <p className={s.tocLabel}>{label}</p>
      <ol ref={list}>
        {sections.map((section, i) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              data-state={i === current ? "current" : i < current ? "passed" : "ahead"}
              aria-current={i === current ? "location" : undefined}
              onClick={() => setOpen(false)}
            >
              {section.title}
            </a>
          </li>
        ))}
      </ol>
      <span
        className={s.tocMark}
        aria-hidden="true"
        data-on={current >= 0 || undefined}
        style={{ height: mark.height, transform: `translateY(${mark.top}px)` }}
      />
    </nav>
  );
}
