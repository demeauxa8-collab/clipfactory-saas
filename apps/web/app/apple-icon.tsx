import { ImageResponse } from "next/og";

export const size = { width: 180, height: 180 };
export const contentType = "image/png";

/** The mark of icon.svg as a square PNG: the iPhone home screen, and the logo given to search engines. */
export default function AppleIcon() {
  const bar = (height: number) => <div style={{ width: 25, height, borderRadius: 11, background: "#0b0b0d", transform: "rotate(-5deg)" }} />;
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", alignItems: "center", justifyContent: "center", gap: 14, background: "#f5f5f7" }}>
        {bar(79)}
        {bar(90)}
        {bar(79)}
      </div>
    ),
    { ...size },
  );
}
