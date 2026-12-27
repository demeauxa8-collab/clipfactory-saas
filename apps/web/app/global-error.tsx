"use client";

import * as React from "react";

// This page replaces the root layout, style sheets included: the colours of
// app/workspace-themes.css are copied here.
const WHITE = { background: "#ffffff", foreground: "#0f1216", muted: "#596069", action: "#0071e3" };

// Last-resort boundary: replaces the root layout when an error escapes every
// other boundary (otherwise the browser shows Next's bare "Application error").
// A full reload, not reset(), is the reliable recovery: the most common cause
// is a page loaded from a previous deployment requesting chunks that no longer
// exist.
export default function GlobalError({
  error,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  React.useEffect(() => {
    void import("@/lib/analytics")
      .then(({ track }) =>
        track("app_error", {
          boundary: "global",
          digest: error.digest ?? null,
          name: error.name,
          message: error.message.slice(0, 200),
          path: window.location.pathname,
        }),
      )
      .catch(() => {
        /* reporting must never block recovery */
      });
  }, [error]);

  return (
    <html lang="fr" translate="no">
      <body
        style={{
          margin: 0,
          minHeight: "100dvh",
          display: "grid",
          placeItems: "center",
          background: WHITE.background,
          color: WHITE.foreground,
          fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
        }}
      >
        <main style={{ maxWidth: 440, padding: "0 20px" }}>
          <h1 style={{ margin: "0 0 12px", fontSize: 32, fontWeight: 700, letterSpacing: "-0.024em", lineHeight: 1.12 }}>
            Cette page s’est arrêtée.
          </h1>
          <p style={{ margin: "0 0 24px", fontSize: 17, lineHeight: 1.55 }}>
            Rien n’est perdu. Recharge-la : ça suffit presque toujours, surtout juste après une mise à jour.
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            style={{
              minHeight: 44,
              padding: "0 24px",
              border: 0,
              borderRadius: 999,
              background: WHITE.action,
              color: WHITE.background,
              font: "inherit",
              fontSize: 16,
              fontWeight: 500,
              cursor: "pointer",
            }}
          >
            Recharger la page
          </button>
          <p lang="en" style={{ margin: "32px 0 0", color: WHITE.muted, fontSize: 15, lineHeight: 1.55 }}>
            This page stopped working. Nothing was lost: reload it.
          </p>
        </main>
      </body>
    </html>
  );
}
