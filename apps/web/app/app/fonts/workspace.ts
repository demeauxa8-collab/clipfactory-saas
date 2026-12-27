import localFont from "next/font/local";

// Schibsted Grotesk (OFL), Latin subset, served by us: no request to a font host.
const workspaceFont = localFont({
  src: "./schibsted-grotesk-latin-wght-normal.woff2",
  weight: "400 900",
  display: "swap",
});

/** On :root, because dialogs are rendered at the end of <body>. */
export const WORKSPACE_FONT = `:root{--font-workspace:${workspaceFont.style.fontFamily}}`;
