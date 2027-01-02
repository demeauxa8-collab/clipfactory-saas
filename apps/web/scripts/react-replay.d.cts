declare const reactReplay: {
  repair(source: string): string | null;
  rule: { test: RegExp; enforce: "pre"; loader: string };
};
export = reactReplay;
