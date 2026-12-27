// Facts side by side: the lines stay aligned on a computer, and a phone gets one
// card per thing compared. Structure from Arc UI's Comparison table (MIT): a wide
// first column, one column on a band, a header that follows the reading. Drawn here as a
// real table without any script, its answers in words, never as ticks.

import type { CSSProperties } from "react";

import type { GridCopy } from "@/content/article";
import type { SiteLocale } from "@/content/pages";

import s from "./compare-grid.module.css";
import { Inline } from "./doc-kit";

export function CompareGrid({ copy, locale }: { copy: GridCopy; locale: SiteLocale }) {
  const { caption, columns, rows, cards, foot } = copy;
  const place = (card: number, line: number) => ({ "--order": card * 100 + line }) as CSSProperties;
  // The roles are restated: a table laid out as cards loses them in some browsers.
  return (
    <figure className={s.grid} data-cards={cards} data-many={columns.length > 3 || undefined}>
      <table role="table" style={{ "--columns": columns.length } as CSSProperties}>
        <caption>{caption}</caption>
        <thead role="rowgroup">
          <tr role="row">
            <td role="cell" className={s.corner} />
            {columns.map((column, i) => (
              <th key={column.name} role="columnheader" scope="col" data-own={column.own} data-dim={column.dim} style={place(i, 0)}>
                {column.href ? (
                  <a href={column.href} target="_blank" rel="noopener noreferrer">
                    {column.name}
                  </a>
                ) : (
                  column.name
                )}
                {column.note ? <small>{column.note}</small> : null}
              </th>
            ))}
          </tr>
        </thead>
        <tbody role="rowgroup">
          {rows.map((row, line) => (
            <tr key={row.label} role="row" data-own={row.own}>
              <th role="rowheader" scope="row">
                <Inline text={row.label} locale={locale} />
              </th>
              {row.cells.map((cell, i) => (
                <td
                  key={columns[i]!.name}
                  role="cell"
                  data-own={columns[i]!.own}
                  data-dim={columns[i]!.dim}
                  data-label={cards === "columns" ? row.label : columns[i]!.name}
                  style={place(i, line + 1)}
                >
                  <Inline text={cell} locale={locale} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {foot ? (
        <figcaption>
          <Inline text={foot} locale={locale} />
        </figcaption>
      ) : null}
    </figure>
  );
}
