/** Accounts something is open to: "everyone", or their ids. The worker and the API read the same list. */
export const openTo = (list: string | undefined, account: string) =>
  (list ?? "").split(",").map((one) => one.trim()).some((one) => one !== "" && ["everyone", account].includes(one));
