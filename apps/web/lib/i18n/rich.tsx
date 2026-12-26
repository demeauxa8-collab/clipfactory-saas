import * as React from "react";

/** A message whose {names} are links or strong words: t("…") without values, then the parts. */
export function Rich({ text, parts }: { text: string; parts: Record<string, React.ReactNode> }) {
  return text.split(/\{(\w+)\}/).map((piece, index) => (
    <React.Fragment key={index}>{index % 2 ? parts[piece] : piece}</React.Fragment>
  ));
}
