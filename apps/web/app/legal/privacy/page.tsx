import { permanentRedirect } from "next/navigation";

// The legal texts moved to dedicated pages (French at the root, English under
// /en/legal). The route stays so existing links keep working.
export default function Page() {
  permanentRedirect("/en/legal/privacy");
}
