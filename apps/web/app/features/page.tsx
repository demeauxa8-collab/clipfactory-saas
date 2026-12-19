import { permanentRedirect } from "next/navigation";

// This English page moved under /en when the site became bilingual. The route
// stays so existing links (and typed routes) keep working.
export default function Page() {
  permanentRedirect("/en/how-it-works");
}
