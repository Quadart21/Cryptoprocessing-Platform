import { useEffect, useRef, useState } from "react";

import { fetchPublicTurnstileConfig } from "../api/public";

const SCRIPT_ID = "cf-turnstile-api";
const SCRIPT_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

type TurnstileApi = {
  render: (
    container: HTMLElement,
    options: {
      sitekey: string;
      action?: string;
      callback?: (token: string) => void;
      "error-callback"?: () => void;
      "expired-callback"?: () => void;
      theme?: "auto" | "light" | "dark";
      size?: "normal" | "compact" | "flexible";
    },
  ) => string;
  reset: (widgetId?: string) => void;
  remove: (widgetId?: string) => void;
};

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

function loadTurnstileScript(): Promise<void> {
  if (typeof window === "undefined") {
    return Promise.resolve();
  }
  if (window.turnstile) {
    return Promise.resolve();
  }
  const existing = document.getElementById(SCRIPT_ID) as HTMLScriptElement | null;
  if (existing) {
    return new Promise((resolve, reject) => {
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener("error", () => reject(new Error("Turnstile script failed")), {
        once: true,
      });
    });
  }
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.id = SCRIPT_ID;
    script.src = SCRIPT_SRC;
    script.async = true;
    script.defer = true;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Turnstile script failed"));
    document.head.appendChild(script);
  });
}

type TurnstileWidgetProps = {
  /** Stable action bound into the token (validated server-side). */
  action: string;
  onTokenChange: (token: string) => void;
  /** Bump after a failed submit so the page can retry with a fresh token. */
  resetKey?: number | string;
};

/**
 * Cloudflare Turnstile widget for public signup / partner apply.
 * Site key from GET /public/turnstile (secret stays on API).
 * Renders nothing when captcha is disabled (local/dev without keys).
 */
export function TurnstileWidget({ action, onTokenChange, resetKey = 0 }: TurnstileWidgetProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const widgetIdRef = useRef<string | null>(null);
  const onTokenChangeRef = useRef(onTokenChange);
  const renderedForKeyRef = useRef<string | null>(null);
  const [siteKey, setSiteKey] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    onTokenChangeRef.current = onTokenChange;
  }, [onTokenChange]);

  useEffect(() => {
    let cancelled = false;
    fetchPublicTurnstileConfig()
      .then((cfg) => {
        if (cancelled) return;
        if (cfg.enabled && cfg.site_key) {
          setSiteKey(cfg.site_key);
        } else {
          setSiteKey(null);
          onTokenChangeRef.current("");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError("Could not load captcha config.");
          setSiteKey(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!siteKey || !containerRef.current) {
      return;
    }
    let cancelled = false;
    const renderKey = `${siteKey}:${action}:${resetKey}`;

    loadTurnstileScript()
      .then(() => {
        if (cancelled || !containerRef.current || !window.turnstile) {
          return;
        }

        // Prefer reset() when the same widget already exists for this surface.
        if (
          widgetIdRef.current &&
          renderedForKeyRef.current &&
          renderedForKeyRef.current.startsWith(`${siteKey}:${action}:`) &&
          renderedForKeyRef.current !== renderKey
        ) {
          onTokenChangeRef.current("");
          try {
            window.turnstile.reset(widgetIdRef.current);
            renderedForKeyRef.current = renderKey;
            return;
          } catch {
            // fall through to re-render
          }
        }

        if (widgetIdRef.current) {
          try {
            window.turnstile.remove(widgetIdRef.current);
          } catch {
            // ignore
          }
          widgetIdRef.current = null;
        }
        containerRef.current.innerHTML = "";
        widgetIdRef.current = window.turnstile.render(containerRef.current, {
          sitekey: siteKey,
          action,
          theme: "dark",
          size: "flexible",
          callback: (token) => onTokenChangeRef.current(token),
          "error-callback": () => onTokenChangeRef.current(""),
          "expired-callback": () => onTokenChangeRef.current(""),
        });
        renderedForKeyRef.current = renderKey;
      })
      .catch(() => {
        if (!cancelled) {
          setLoadError("Could not load captcha.");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [siteKey, action, resetKey]);

  useEffect(() => {
    return () => {
      onTokenChangeRef.current("");
      if (widgetIdRef.current && window.turnstile) {
        try {
          window.turnstile.remove(widgetIdRef.current);
        } catch {
          // ignore
        }
        widgetIdRef.current = null;
      }
      renderedForKeyRef.current = null;
    };
  }, []);

  if (loadError) {
    return <p className="nc-error lp-auth-turnstile-error">{loadError}</p>;
  }
  if (!siteKey) {
    return null;
  }

  return <div className="lp-auth-turnstile" ref={containerRef} data-action={action} />;
}
