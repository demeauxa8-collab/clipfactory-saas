import type { ReactNode } from "react";
import { AccountNotice } from "@/components/workspace/account-notice";
import { cn } from "@/lib/utils";
import { getAccount } from "@/lib/workspace/account";

/**
 * Width and rhythm shared by every page, with what blocks the account on top.
 * `aside`: what explains the page, in a panel on its right; under it when there is no room, unless
 * it is `besideOnly`: the page then says it in its own way.
 */
export async function Page({
  children,
  aside,
  besideOnly = false,
  narrow = false,
}: {
  children: ReactNode;
  aside?: ReactNode;
  besideOnly?: boolean;
  narrow?: boolean;
}) {
  const account = await getAccount();
  if (aside)
    return (
      <main id="main-content" className="@container flex-1">
        <div className="grid min-h-full @max-[959px]:grid-cols-[minmax(0,1fr)] @min-[960px]:grid-cols-[minmax(0,1fr)_360px]">
          <div className="min-w-0 px-8 pt-6 pb-12 max-md:px-4">
            <AccountNotice state={account?.state ?? null} balance={account?.balance ?? null} renewal={account?.renewal ?? null} />
            {children}
          </div>
          <aside
            className={cn(
              "border-t border-border bg-surface px-8 pt-6 pb-12 max-md:px-4 @min-[960px]:border-t-0 @min-[960px]:border-l @min-[960px]:px-6",
              besideOnly && "@max-[959px]:hidden",
            )}
          >
            {aside}
          </aside>
        </div>
      </main>
    );
  return (
    <main
      id="main-content"
      className={cn("mx-auto w-full px-8 pt-6 pb-16 max-md:px-4", narrow ? "max-w-[768px]" : "max-w-[1180px]")}
    >
      <AccountNotice state={account?.state ?? null} balance={account?.balance ?? null} renewal={account?.renewal ?? null} />
      {children}
    </main>
  );
}
