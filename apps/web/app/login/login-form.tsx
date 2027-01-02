"use client";

import * as React from "react";
import Script from "next/script";
import { Notice } from "@/components/workspace/parts";
import { VideoThumb } from "@/components/workspace/thumb";
import { Button } from "@/components/workspace/ui/button";
import { Input } from "@/components/workspace/ui/input";
import { track } from "@/lib/analytics";
import { rememberLinkAsked } from "@/lib/auth/link";
import { safeProtectedPath } from "@/lib/auth/redirect";
import { useI18n } from "@/lib/i18n/client";
import { Rich } from "@/lib/i18n/rich";
import { createSupabaseBrowserClient } from "@/lib/supabase/browser";
import { rememberMethod, type SignInMethod } from "./last-method";

const API_URL = "/api/backend";
const TURNSTILE_SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY ?? "";
const SUPABASE_URL = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "";

type TurnstileWidgetId = string;

declare global {
  interface Window {
    turnstile?: {
      render: (
        container: HTMLElement,
        options: {
          sitekey: string;
          size: "invisible";
          callback: (token: string) => void;
          "error-callback": () => void;
          "expired-callback": () => void;
        },
      ) => TurnstileWidgetId;
      execute: (widgetId: TurnstileWidgetId) => void;
      reset: (widgetId: TurnstileWidgetId) => void;
    };
  }
}

type Problem = "linkExpired" | "failed" | "emailNotSent" | "tooManyLinks" | "robotCheck" | "unavailable";

/** Supabase refuses a second e-mail to the same address within a minute. */
const RESEND_AFTER_S = 60;

export function LoginForm({
  searchParams,
  video,
  lastMethod,
  insideApp,
  legal,
}: {
  searchParams: { next?: string; error?: string; auth?: string };
  /** Pasted on the site: shown here, so that nobody fears having lost it. */
  video: string | null;
  lastMethod: SignInMethod | null;
  /** Opened in the browser of an app, where Google signs nobody in: the e-mail goes first. */
  insideApp: boolean;
  /** What continuing means: said with the buttons, gone with them. */
  legal: React.ReactNode;
}) {
  const { t } = useI18n();
  const [email, setEmail] = React.useState("");
  const [busy, setBusy] = React.useState<SignInMethod | null>(null);
  /** How many links have left for this address. None yet: the form is on screen. */
  const [sent, setSent] = React.useState(0);
  const [problem, setProblem] = React.useState<Problem | null>(null);
  const [turnstileReady, setTurnstileReady] = React.useState(false);
  const [resendIn, startResendWait] = useCountdown();
  const emailInputRef = React.useRef<HTMLInputElement | null>(null);
  const sentTitleRef = React.useRef<HTMLHeadingElement | null>(null);
  const problemRef = React.useRef<HTMLDivElement | null>(null);
  const widgetRef = React.useRef<HTMLDivElement | null>(null);
  const widgetIdRef = React.useRef<TurnstileWidgetId | null>(null);
  const scriptBlockedRef = React.useRef(false);
  const turnstilePromiseRef = React.useRef<{
    resolve: (token: string) => void;
    reject: (error: Error) => void;
  } | null>(null);
  const authConfigured = SUPABASE_URL !== "" && SUPABASE_ANON_KEY !== "";
  const turnstileEnabled =
    TURNSTILE_SITE_KEY !== "" && TURNSTILE_SITE_KEY !== "TODO";
  const nextPath = safeProtectedPath(searchParams.next);

  function callbackUrl(): string {
    return `${window.location.origin}/auth/callback?next=${encodeURIComponent(nextPath)}`;
  }

  const renderTurnstile = React.useCallback(() => {
    if (
      !turnstileEnabled ||
      !turnstileReady ||
      !widgetRef.current ||
      widgetIdRef.current
    ) {
      return;
    }
    if (!window.turnstile) return;
    widgetIdRef.current = window.turnstile.render(widgetRef.current, {
      sitekey: TURNSTILE_SITE_KEY,
      size: "invisible",
      callback(token) {
        turnstilePromiseRef.current?.resolve(token);
        turnstilePromiseRef.current = null;
      },
      "error-callback"() {
        turnstilePromiseRef.current?.reject(
          new Error("Turnstile verification failed"),
        );
        turnstilePromiseRef.current = null;
      },
      "expired-callback"() {
        if (widgetIdRef.current) {
          window.turnstile?.reset(widgetIdRef.current);
        }
      },
    });
  }, [turnstileEnabled, turnstileReady]);

  React.useEffect(() => {
    renderTurnstile();
  }, [renderTurnstile]);

  async function executeTurnstile(): Promise<string> {
    // The check may still be on its way: the click waits for it, ten seconds at most.
    for (let tries = 0; !widgetIdRef.current && !scriptBlockedRef.current && tries < 100; tries++) {
      await new Promise((resolve) => window.setTimeout(resolve, 100));
    }
    const widgetId = widgetIdRef.current;
    if (!widgetId || !window.turnstile) {
      throw new Error("Turnstile is not ready yet");
    }

    return await new Promise<string>((resolve, reject) => {
      turnstilePromiseRef.current = { resolve, reject };
      const timeout = window.setTimeout(() => {
        if (turnstilePromiseRef.current) {
          turnstilePromiseRef.current.reject(new Error("Turnstile timed out"));
          turnstilePromiseRef.current = null;
        }
      }, 10_000);

      const originalResolve = resolve;
      turnstilePromiseRef.current.resolve = (token: string) => {
        window.clearTimeout(timeout);
        originalResolve(token);
      };
      const originalReject = reject;
      turnstilePromiseRef.current.reject = (error: Error) => {
        window.clearTimeout(timeout);
        originalReject(error);
      };
      window.turnstile?.execute(widgetId);
    });
  }

  /** What stands in the way of the robot check. Null: the visitor may go on. */
  async function robotProblem(): Promise<Problem | null> {
    if (!turnstileEnabled) return null;
    const token = await executeTurnstile().catch(() => null);
    if (!token) return "robotCheck";
    const response = await fetch(`${API_URL}/auth/turnstile/verify`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    }).catch(() => null);
    if (widgetIdRef.current) {
      window.turnstile?.reset(widgetIdRef.current);
    }
    if (response?.ok) return null;
    return response?.status === 403 ? "robotCheck" : "unavailable";
  }

  React.useEffect(() => {
    // Filled while the page was still loading: the address is in the field, not in the state.
    if (emailInputRef.current?.value) setEmail(emailInputRef.current.value);
    // Back from Google's page, a browser may show this one as it was left: still waiting.
    const onShow = (event: PageTransitionEvent) => {
      if (event.persisted) setBusy(null);
    };
    window.addEventListener("pageshow", onShow);
    return () => window.removeEventListener("pageshow", onShow);
  }, []);

  async function continueWithGoogle() {
    setBusy("google");
    setProblem(null);
    void track("login_attempt", { method: "google" });
    const refused = await robotProblem();
    if (refused) {
      setBusy(null);
      setProblem(refused);
      return;
    }
    try {
      const { error } = await createSupabaseBrowserClient().auth.signInWithOAuth({
        provider: "google",
        // Nothing here reads Google on the visitor's behalf: they pick an account, and that is all.
        options: { redirectTo: callbackUrl(), queryParams: { prompt: "select_account" } },
      });
      if (error) throw error;
      // Google's page is on its way: this one stays busy until it leaves.
      rememberMethod("google");
    } catch {
      setBusy(null);
      setProblem("failed");
    }
  }

  async function sendLink() {
    setBusy("email");
    setProblem(null);
    void track("login_attempt", { method: "magic_link" });
    try {
      const refused = await robotProblem();
      if (refused) {
        setProblem(refused);
        return;
      }
      const { error } = await createSupabaseBrowserClient().auth.signInWithOtp({
        email,
        options: { emailRedirectTo: callbackUrl() },
      });
      if (error) {
        setProblem(error.status === 429 ? "tooManyLinks" : "emailNotSent");
        return;
      }
      rememberMethod("email");
      rememberLinkAsked();
      startResendWait(RESEND_AFTER_S);
      setSent((links) => links + 1);
    } catch {
      setProblem("emailNotSent");
    } finally {
      setBusy(null);
    }
  }

  function changeAddress() {
    setProblem(null);
    setSent(0);
    // A typing mistake is the usual reason: the address is still there, ready to be corrected.
    requestAnimationFrame(() => emailInputRef.current?.select());
  }

  // The form and what replaces it are two pages for whoever cannot see them change.
  const linkSent = sent > 0;
  React.useEffect(() => {
    if (linkSent) sentTitleRef.current?.focus();
  }, [linkSent]);
  React.useEffect(() => {
    if (problem) problemRef.current?.scrollIntoView({ block: "nearest" });
  }, [problem]);

  // Why the visitor landed here goes above the form, where a phone shows it without
  // scrolling. The answer to a click goes under the button, and is brought into view.
  const arrival: Problem | null = !searchParams.error
    ? null
    : searchParams.error === "link_expired"
      ? "linkExpired"
      : "failed";
  const notice = (which: Problem) => (
    <div ref={problemRef} id="login-problem">
      <Notice tone="bad" role="alert" title={t(`login.${which}.title`)}>
        {t(`login.${which}.body`)}
      </Notice>
    </div>
  );
  const or = (
    <div className="my-5 flex items-center gap-3 text-[13px] text-muted-foreground">
      <span aria-hidden="true" className="h-px flex-1 bg-border" />
      {t("login.or")}
      <span aria-hidden="true" className="h-px flex-1 bg-border" />
    </div>
  );
  return (
    <>
      {turnstileEnabled && (
        <>
          <Script
            src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
            async
            defer
            // Not onLoad: it says nothing to a page opened again without a reload.
            onReady={() => setTurnstileReady(true)}
            onError={() => {
              scriptBlockedRef.current = true;
            }}
          />
          <div ref={widgetRef} className="size-0 overflow-hidden" />
        </>
      )}

      {linkSent ? (
        <div className="ws-appear">
          <h1
            ref={sentTitleRef}
            tabIndex={-1}
            // uikit-disable outline-none: focus is moved here to be read aloud, nothing can be pressed
            className="text-[24px] leading-tight font-semibold tracking-[-0.02em] outline-none"
          >
            {t("login.sent.title")}
          </h1>
          <p role="status" className="mt-2 text-[15px] leading-relaxed text-muted-foreground">
            <Rich
              text={t(sent > 1 ? "login.sent.again" : "login.sent.body")}
              parts={{
                email: <strong className="font-medium [overflow-wrap:anywhere] text-foreground">{email}</strong>,
              }}
            />
          </p>
          <p className="mt-6 text-[15px] leading-relaxed text-muted-foreground">{t("login.sent.nothing")}</p>
          <div className="mt-3 flex flex-col gap-2">
            <Button
              type="button"
              variant="outline"
              size="lg"
              onClick={() => void sendLink()}
              inactive={busy !== null || resendIn > 0}
              className="w-full tabular-nums aria-disabled:text-muted-foreground aria-disabled:opacity-100"
            >
              {busy
                ? t("login.sendBusy")
                : resendIn > 0
                  ? t("login.sent.resendIn", { seconds: resendIn })
                  : t("login.sent.resend")}
            </Button>
            <Button type="button" variant="ghost" size="lg" onClick={changeAddress} inactive={busy !== null} className="w-full">
              {t("login.sent.change")}
            </Button>
          </div>
          {problem ? <div className="mt-4">{notice(problem)}</div> : null}
        </div>
      ) : (
        <>
          <h1 className="text-[24px] leading-tight font-semibold tracking-[-0.02em] text-balance">{t("login.title")}</h1>
          <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground">
            {t(lastMethod ? `login.lastTime.${lastMethod}` : "login.lead")}
          </p>
          {video ? (
            <p className="mt-5 flex items-center gap-3 text-[14px] leading-snug font-medium">
              <VideoThumb source={`https://youtu.be/${video}`} className="w-20" />
              {t("login.video")}
            </p>
          ) : null}

          {/* The middleware sends people here when it cannot reach Supabase: their session may be fine. */}
          {searchParams.auth === "unavailable" || !authConfigured ? (
            <div className="mt-6">
              <Notice
                role="status"
                title={t(authConfigured ? "login.unavailable.title" : "login.notConfigured.title")}
              >
                {t(authConfigured ? "login.unavailable.body" : "login.notConfigured.body")}
              </Notice>
            </div>
          ) : null}
          {!problem && arrival ? <div className="mt-6">{notice(arrival)}</div> : null}

          {insideApp ? null : (
            <>
              <Button
                type="button"
                variant="outline"
                size="lg"
                onClick={() => void continueWithGoogle()}
                disabled={!authConfigured}
                inactive={busy !== null}
                className="mt-6 w-full gap-2.5 border-input"
              >
                <GoogleIcon />
                {t(busy === "google" ? "login.googleBusy" : "login.google")}
              </Button>
              {or}
            </>
          )}

          <form
            className={insideApp ? "mt-6" : undefined}
            onSubmit={(event) => {
              event.preventDefault();
              void sendLink();
            }}
            aria-busy={busy === "email"}
          >
            <label htmlFor="email" className="mb-1.5 block text-[14px] font-medium">
              {t("login.email")}
            </label>
            <Input
              ref={emailInputRef}
              id="email"
              type="email"
              required
              autoComplete="email"
              inputMode="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              disabled={!authConfigured}
              readOnly={busy === "email"}
              aria-describedby={problem || arrival ? "login-problem" : undefined}
              className="h-10"
            />
            <Button type="submit" size="lg" disabled={!authConfigured} inactive={busy !== null} className="mt-3 w-full">
              {t(busy === "email" ? "login.sendBusy" : "login.send")}
            </Button>
          </form>

          {problem ? <div className="mt-4">{notice(problem)}</div> : null}
          {insideApp ? (
            <>
              {or}
              <p className="text-center text-[15px] leading-relaxed text-balance text-muted-foreground">
                {t("login.googleElsewhere")}
              </p>
            </>
          ) : null}
          <p className="mt-8 text-[13px] leading-relaxed text-muted-foreground">{legal}</p>
        </>
      )}
    </>
  );
}

/** Seconds left, and how to start again. */
function useCountdown() {
  const [end, setEnd] = React.useState(0);
  const [left, setLeft] = React.useState(0);
  React.useEffect(() => {
    if (!end) return;
    const tick = () => {
      const seconds = Math.max(0, Math.ceil((end - Date.now()) / 1000));
      setLeft(seconds);
      if (!seconds) window.clearInterval(id);
    };
    const id = window.setInterval(tick, 1000);
    tick();
    return () => window.clearInterval(id);
  }, [end]);
  return [left, (seconds: number) => setEnd(Date.now() + seconds * 1000)] as const;
}

function GoogleIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        d="M21.35 11.1H12v3.2h5.35c-.23 1.36-.91 2.51-1.95 3.28v2.72h3.15c1.84-1.7 2.9-4.2 2.9-7.2 0-.74-.07-1.46-.2-2z"
        fill="#4285F4"
      />
      <path
        d="M12 22c2.7 0 4.96-.9 6.6-2.42l-3.15-2.72c-.87.58-1.98.93-3.45.93-2.65 0-4.9-1.79-5.7-4.19H3.07v2.62A9.99 9.99 0 0 0 12 22z"
        fill="#34A853"
      />
      <path
        d="M6.3 13.6A6 6 0 0 1 5.95 12c0-.56.1-1.1.27-1.6V7.78H3.07A10 10 0 0 0 2 12c0 1.6.38 3.1 1.07 4.42L6.3 13.6z"
        fill="#FBBC05"
      />
      <path
        d="M12 6.4c1.47 0 2.78.5 3.82 1.5l2.85-2.84A9.97 9.97 0 0 0 12 2 9.99 9.99 0 0 0 3.07 7.78L6.3 10.4c.8-2.4 3.05-4 5.7-4z"
        fill="#EA4335"
      />
    </svg>
  );
}
