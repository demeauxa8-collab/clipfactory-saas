// Lets Node's own test runner load the site's files as Next does: "@/…" starts at apps/web,
// and an import may leave its extension out.
import { registerHooks } from "node:module";

const WEB = new URL("../", import.meta.url);

registerHooks({
  resolve(specifier, context, nextResolve) {
    const target = specifier.startsWith("@/") ? new URL(specifier.slice(2), WEB).href : specifier;
    let notFound;
    for (const extension of ["", ".ts", ".js"]) {
      try {
        return nextResolve(target + extension, context);
      } catch (error) {
        if (error.code !== "ERR_MODULE_NOT_FOUND") throw error;
        notFound ??= error;
      }
    }
    throw notFound;
  },
});
