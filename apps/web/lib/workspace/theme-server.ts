import { cache } from "react";
import { cookies } from "next/headers";
import { getAccount } from "@/lib/workspace/account";
import { readThemeCookie, resolveTheme, THEME_COOKIE } from "@/lib/workspace/theme";

/** The theme of this request, decided on the server: the first picture has the right colours. */
export const getTheme = cache(async () => {
  const [account, store] = await Promise.all([getAccount(), cookies()]);
  if (!account) return resolveTheme(undefined, null);
  return resolveTheme(account.theme, readThemeCookie(store.get(THEME_COOKIE)?.value, account.key));
});
