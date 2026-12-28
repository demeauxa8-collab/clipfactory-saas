// A text to copy and send. Beside each line, what it is for: that part stays on the page.
// The action comes once the text is read; with room, it sits at the end of the title bar,
// as on Resend's code panel (kept reference).

import type { MessageCopy } from "@/content/article";

import { CopyButton } from "./demos/copy-button";
import s from "./message-sheet.module.css";

export function MessageSheet({ copy }: { copy: MessageCopy }) {
  return (
    <figure className={s.sheet}>
      <figcaption className={s.bar}>{copy.title}</figcaption>
      {copy.lines.map(({ text, why }) => (
        <div key={text} className={s.line}>
          <p>{text}</p>
          {why ? <p className={s.why}>{why}</p> : null}
        </div>
      ))}
      <div className={s.copy}>
        <CopyButton text={copy.lines.map(({ text }) => text).join("\n\n")} labels={copy.copy} />
      </div>
    </figure>
  );
}
