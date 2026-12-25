import type { ReactNode } from "react";
import { AccountNotice } from "@/components/workspace/account-notice";
import { cn } from "@/lib/utils";
import { getAccount } from "@/lib/workspace/account";

/** Width and rhythm shared by every page, with what blocks the account on top. */
export async function Page({ children, narrow = false }: { children: ReactNode; narrow?: boolean }) {
  const account = await getAccount();
  return (
    <main
      id="main-content"
      className={cn("mx-auto w-full px-8 pt-6 pb-16 max-md:px-4", narrow ? "max-w-[768px]" : "max-w-[1180px]")}
    >
      <AccountNotice state={account?.state ?? null} balance={account?.balance ?? null} />
      {children}
    </main>
  );
}
