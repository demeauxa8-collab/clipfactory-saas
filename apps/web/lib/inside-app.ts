/**
 * The browsers built into apps. Google signs nobody in there: it answers "disallowed_useragent"
 * (https://developers.google.com/identity/protocols/oauth2/web-server).
 *
 * Each app leaves its name in the User-Agent, and none of them documents it: these words were read in
 * real headers, kept with their sources in inside-app.test.ts.
 *
 * Discord is not here on purpose. It opens a link in the phone's own browser, where Google works.
 */
const NAMES = [
  "musical_ly", // TikTok
  "trill_", // TikTok
  "AppName/ultralite", // TikTok Lite
  "BytedanceWebview", // TikTok
  "Instagram",
  "Snapchat",
  "FBAN/", // Facebook and Messenger
  "FB_IAB/", // Facebook and Messenger, on Android
  "LinkedInApp",
];

export function insideApp(userAgent?: string | null): boolean {
  return NAMES.some((name) => userAgent?.includes(name));
}
