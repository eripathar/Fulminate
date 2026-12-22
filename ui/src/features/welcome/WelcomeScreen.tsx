import { useEffect, useRef, useState, type FormEvent, type PointerEvent as ReactPointerEvent } from "react";
import { ArrowRight, CloudRain, SlidersHorizontal, Sparkles, X } from "lucide-react";
import { requestJson } from "../../api/client";
import { isRemoteBrowser } from "../../api/runtimeMode";
import { clearApplicationSession, restoreApplicationSession, setApplicationSession } from "../../api/appSession";
import { ApiError } from "../../api/requestTransport";
import { GoldDustBackdrop } from "../../shared/components/GoldDustBackdrop";

const SHOW_MATRIX_SETTINGS = false;
const DEFAULT_MATRIX_SPEED = 0.95;
const DEFAULT_MATRIX_DENSITY = 38;

const COMPLIANCE_TOKENS = [
  "₹", "₹", "₹/Cr", "₹/Lakh", "Cr", "Dr", "P&L", "Ledger", "Voucher", "Trial Bal", "Tally", "Excel", "UDIN",
  "GST", "GST", "GSTIN", "GSTR-1", "GSTR-2A", "GSTR-2B", "GSTR-3B", "GSTR-9", "GSTR-9C", "CMP-08", "ITC-04",
  "CGST", "SGST", "IGST", "UTGST", "RCM", "ITC Claim", "Cash Ledger", "Credit Ledger", "Tax Liability", "Late Fee",
  "E-Way Bill", "e-Invoice", "IRN", "QR Code", "HSN", "B2B", "B2C", "Debit Note", "Credit Note", "Tax Invoice",
  "DRC-01", "DRC-03", "ASMT-10", "Sec 73", "Sec 74", "0%", "5%", "12%", "18%", "28%", "TDS 194C", "PAN", "TAN",
];

type WelcomeScreenProps = { onContinue: () => void; notice?: string; initialPasswordChange?: boolean; initialSetupUsername?: string | null; consumeSetupUsername?: () => void };

export function WelcomeScreen({ onContinue, notice = "", initialPasswordChange = false, initialSetupUsername = null, consumeSetupUsername }: WelcomeScreenProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const pointerRef = useRef({ x: -1000, y: -1000, active: false });
  const usernameRef = useRef<HTMLInputElement | null>(null);
  const passwordRef = useRef<HTMLInputElement | null>(null);
  const [backgroundStyle, setBackgroundStyle] = useState<"rain" | "dust">("rain");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [speed, setSpeed] = useState(DEFAULT_MATRIX_SPEED);
  const [density, setDensity] = useState(DEFAULT_MATRIX_DENSITY);
  const [username, setUsername] = useState(initialSetupUsername ?? "");
  const [password, setPassword] = useState("");
  const [changingPassword, setChangingPassword] = useState(initialPasswordChange);
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [signingIn, setSigningIn] = useState(false);
  const [signInError, setSignInError] = useState("");
  const [showRecovery, setShowRecovery] = useState(false);
  const [focusPasswordAfterError, setFocusPasswordAfterError] = useState(false);
  const enableInitialFocus = typeof window !== "undefined" && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  const signIn = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (signingIn) return;
    setSigningIn(true);
    setSignInError("");
    try {
      const result = await requestJson<{ session_token: string; expires_in_seconds: number; user: { role: string; must_change_password: boolean } }>("/api/app-auth/login", {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), password }),
      });
      setPassword("");
      if (result.user.must_change_password) {
        restoreApplicationSession(result.session_token, result.user.role, result.expires_in_seconds);
        setChangingPassword(true);
        return;
      }
      const persisted = await setApplicationSession(result.session_token, result.user.role, result.expires_in_seconds);
      if (!persisted) window.alert("Signed in, but the sign-in could not be saved. Reloading may require signing in again or restore a previously saved account.");
      onContinue();
    } catch (error) {
      setSignInError(error instanceof Error ? error.message : "Sign-in failed. Try again.");
      setFocusPasswordAfterError(error instanceof ApiError && error.status === 401);
    } finally {
      setSigningIn(false);
    }
  };

  const changePassword = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSigningIn(true); setSignInError("");
    try {
      await requestJson("/api/app-auth/change-initial-password", { method: "POST", body: JSON.stringify({ password: newPassword, confirmation }) });
      setNewPassword(""); setConfirmation(""); setChangingPassword(false);
      clearApplicationSession();
      setSignInError("Password changed. Sign in with your new password.");
    } catch (error) {
      setSignInError(error instanceof Error ? error.message : "Password change failed. Try again.");
    } finally { setSigningIn(false); }
  };

  const cancelPasswordChange = async () => {
    try { await requestJson("/api/app-auth/logout", { method: "POST", body: "{}" }); } catch { /* local sign-out still clears the session */ }
    clearApplicationSession(); setNewPassword(""); setConfirmation(""); setChangingPassword(false);
  };

  useEffect(() => {
    if (initialSetupUsername) consumeSetupUsername?.();
  }, []);

  useEffect(() => {
    if (!enableInitialFocus) return;
    const usernameInput = usernameRef.current;
    if (usernameInput?.value.trim() && document.activeElement === usernameInput) {
      passwordRef.current?.focus();
    }
  }, [enableInitialFocus]);

  useEffect(() => {
    if (!focusPasswordAfterError || signingIn) return;
    passwordRef.current?.focus();
    setFocusPasswordAfterError(false);
  }, [focusPasswordAfterError, signingIn]);

  useEffect(() => {
    if (backgroundStyle !== "rain") return;
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let width = 0;
    let height = 0;
    let lastTime = 0;
    let streams: Array<{ x: number; y: number; speed: number; tokens: string[]; size: number; opacity: number; column: number }> = [];

    const resize = () => {
      const bounds = canvas.getBoundingClientRect();
      const ratio = window.devicePixelRatio || 1;
      width = bounds.width;
      height = bounds.height;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      if (reducedMotion.matches) {
        context.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--color-canvas").trim() || "#10141a";
        context.fillRect(0, 0, width, height);
      }
      const fontSize = 12;
      const columnWidth = Math.max(16, fontSize * 1.55);
      const columns = Math.floor(width / columnWidth);
      const activeColumns = Math.max(1, Math.floor(columns * density / 100));
      streams = Array.from({ length: activeColumns }, (_, index) => {
        const column = Math.floor(index * columns / activeColumns);
        const size = fontSize * (0.9 + Math.random() * 0.25);
        return {
          x: column * columnWidth + columnWidth / 2,
          y: Math.random() * -height,
          speed: (1.1 + Math.random() * 1.5) * speed,
          size,
          opacity: 0.25 + Math.random() * 0.35,
          column,
          tokens: Array.from({ length: 10 + Math.floor(Math.random() * 12) }, () => COMPLIANCE_TOKENS[Math.floor(Math.random() * COMPLIANCE_TOKENS.length)]),
        };
      });
    };

    const render = (time: number) => {
      const elapsed = Math.min((time - lastTime) / 1000, 0.05);
      lastTime = time;
      context.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--color-canvas").trim() || "#10141a";
      context.fillRect(0, 0, width, height);
      context.textAlign = "center";
      context.textBaseline = "top";
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--color-accent-text").trim() || "#ffc637";
      for (const stream of streams) {
        stream.y += stream.speed * 60 * elapsed;
        if (stream.y - stream.tokens.length * stream.size * 1.5 > height) stream.y = -Math.random() * height * 0.6;
      }

      let focusedToken: { streamIndex: number; tokenIndex: number; distance: number } | null = null;
      if (pointerRef.current.active) {
        for (let streamIndex = 0; streamIndex < streams.length; streamIndex += 1) {
          const stream = streams[streamIndex];
          for (let tokenIndex = 0; tokenIndex < stream.tokens.length; tokenIndex += 1) {
            const token = stream.tokens[tokenIndex];
            const tokenY = stream.y - tokenIndex * stream.size * 1.5 + stream.size / 2;
            const distance = Math.hypot(stream.x - pointerRef.current.x, tokenY - pointerRef.current.y);
            if (distance <= Math.max(18, stream.size * 1.6) && (!focusedToken || distance < focusedToken.distance)) {
              focusedToken = { streamIndex, tokenIndex, distance };
            }
          }
        }
      }
      for (let streamIndex = 0; streamIndex < streams.length; streamIndex += 1) {
        const stream = streams[streamIndex];
        for (let tokenIndex = 0; tokenIndex < stream.tokens.length; tokenIndex += 1) {
          const y = stream.y - tokenIndex * stream.size * 1.5;
          if (y < -24 || y > height + 24) continue;
          const isHead = tokenIndex === 0;
          const fade = 1 - tokenIndex / stream.tokens.length;
          const isFocused = focusedToken?.streamIndex === streamIndex && focusedToken.tokenIndex === tokenIndex;
          context.font = `${isFocused ? "800" : isHead ? "700" : "500"} ${stream.size * (isFocused ? 1.12 : 1)}px "JetBrains Mono", monospace`;
          context.fillStyle = isFocused || isHead ? accent : "#b7791f";
          context.shadowColor = accent;
          context.shadowBlur = isFocused ? 12 : 0;
          context.globalAlpha = isFocused ? 1 : stream.opacity * (fade * 0.85 + 0.15);
          context.fillText(stream.tokens[tokenIndex], stream.x, y);
          context.shadowBlur = 0;
        }
      }
      context.globalAlpha = 1;
      context.shadowBlur = 0;
      frame = window.requestAnimationFrame(render);
    };

    const start = () => {
      window.cancelAnimationFrame(frame);
      if (reducedMotion.matches) {
        resize();
        context.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--color-canvas").trim() || "#10141a";
        context.fillRect(0, 0, width, height);
        return;
      }
      lastTime = performance.now();
      frame = window.requestAnimationFrame(render);
    };

    resize();
    start();
    window.addEventListener("resize", resize);
    reducedMotion.addEventListener("change", start);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      reducedMotion.removeEventListener("change", start);
    };
  }, [backgroundStyle, density, speed]);

  const trackPointer = (event: ReactPointerEvent<HTMLElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    pointerRef.current = { x: event.clientX - bounds.left, y: event.clientY - bounds.top, active: true };
  };

  const clearPointer = () => {
    pointerRef.current.active = false;
  };

  return (
    <div className="welcome-screen" onPointerMove={trackPointer} onPointerLeave={clearPointer}>
      <div className="welcome-screen__tools">
        {SHOW_MATRIX_SETTINGS && backgroundStyle === "rain" ? (
          <button
            className="welcome-screen__tool-button"
            type="button"
            aria-label={settingsOpen ? "Close matrix settings" : "Open matrix settings"}
            aria-expanded={settingsOpen}
            aria-controls="welcome-matrix-settings"
            onClick={() => setSettingsOpen((open) => !open)}
          >
            <SlidersHorizontal aria-hidden="true" />
          </button>
        ) : null}
        <div className="welcome-screen__mode-switch" role="group" aria-label="Background style">
          <button
            className={`welcome-screen__mode-button${backgroundStyle === "rain" ? " welcome-screen__mode-button--active" : ""}`}
            type="button"
            aria-label="Matrix rain background"
            aria-pressed={backgroundStyle === "rain"}
            title="Matrix rain"
            onClick={() => setBackgroundStyle("rain")}
          >
            <CloudRain aria-hidden="true" />
          </button>
          <button
            className={`welcome-screen__mode-button${backgroundStyle === "dust" ? " welcome-screen__mode-button--active" : ""}`}
            type="button"
            aria-label="Gold dust background"
            aria-pressed={backgroundStyle === "dust"}
            title="Gold dust"
            onClick={() => {
              setBackgroundStyle("dust");
              setSettingsOpen(false);
            }}
          >
            <Sparkles aria-hidden="true" />
          </button>
        </div>
      </div>
      {backgroundStyle === "rain" ? (
        <>
          <canvas ref={canvasRef} className="welcome-screen__matrix" aria-hidden="true" />
          <div className="welcome-screen__vignette" aria-hidden="true" />
          <div className="welcome-screen__glow" aria-hidden="true" />
        </>
      ) : <GoldDustBackdrop className="welcome-screen__dust" showCenterGlow={false} />}
      {SHOW_MATRIX_SETTINGS && settingsOpen ? (
        <aside id="welcome-matrix-settings" className="welcome-settings" aria-label="Matrix animation settings">
          <div className="welcome-settings__heading">
            <span><Sparkles aria-hidden="true" /> Matrix stream tuning</span>
            <button type="button" aria-label="Close matrix settings" onClick={() => setSettingsOpen(false)}><X aria-hidden="true" /></button>
          </div>
          <label className="welcome-settings__control" htmlFor="welcome-matrix-speed">
            <span>GST rain velocity <output>{speed.toFixed(1)}×</output></span>
            <input id="welcome-matrix-speed" type="range" min="0.3" max="2.5" step="0.1" value={speed} onChange={(event) => setSpeed(Number(event.target.value))} />
          </label>
          <label className="welcome-settings__control" htmlFor="welcome-matrix-density">
            <span>Line density <output>{density}%</output></span>
            <input id="welcome-matrix-density" type="range" min="15" max="70" step="1" value={density} onChange={(event) => setDensity(Number(event.target.value))} />
          </label>
          <p>Hover over a token to bring it into focus.</p>
        </aside>
      ) : null}
      <section className="welcome-card" aria-labelledby="welcome-title">
        <h1 id="welcome-title">{changingPassword ? "Change administrator password" : "Welcome back"}</h1>
        {notice ? <p className="welcome-card__error" role="status">{notice}</p> : null}

        {changingPassword ? <form className="welcome-card__form" onSubmit={(event) => void changePassword(event)}>
          <label htmlFor="new-admin-password">New password (at least 8 characters)</label>
          <div className="welcome-card__input"><input id="new-admin-password" type="password" autoComplete="new-password" minLength={8} required value={newPassword} onChange={(event) => setNewPassword(event.target.value)} disabled={signingIn} /></div>
          <label htmlFor="confirm-admin-password">Confirm password</label>
          <div className="welcome-card__input"><input id="confirm-admin-password" type="password" autoComplete="new-password" minLength={8} required value={confirmation} onChange={(event) => setConfirmation(event.target.value)} disabled={signingIn} /></div>
          {signInError ? <p className="welcome-card__error" role="alert">{signInError}</p> : null}
          <button className="welcome-card__continue" type="submit" disabled={signingIn}>Change password</button>
          <button type="button" onClick={() => void cancelPasswordChange()} disabled={signingIn}>Sign out</button>
        </form> : <form className="welcome-card__form" onSubmit={(event) => void signIn(event)}>
          <label htmlFor="welcome-identifier">Username</label>
          <div className="welcome-card__input">
            <input ref={usernameRef} id="welcome-identifier" type="text" autoComplete="username" autoFocus={enableInitialFocus} required value={username}
              onChange={(event) => setUsername(event.target.value)} disabled={signingIn} />
          </div>
          <label htmlFor="welcome-password">Password</label>
          <div className="welcome-card__input">
            <input ref={passwordRef} id="welcome-password" type="password" autoComplete="current-password" required value={password}
              onChange={(event) => setPassword(event.target.value)} disabled={signingIn} />
          </div>
          {signInError ? <p className="welcome-card__error" role="alert">{signInError}</p> : null}
          <button className="welcome-card__continue" type="submit" disabled={signingIn}>
            <span>{signingIn ? "Signing in..." : "Sign in"}</span>
            <ArrowRight aria-hidden="true" />
          </button>
          <button className="welcome-card__recovery" type="button" aria-expanded={showRecovery} onClick={() => setShowRecovery((open) => !open)}>Forgot password?</button>
          {showRecovery ? <p className="welcome-card__note">{isRemoteBrowser() ? "Contact the host administrator to recover the administrator password." : <>Close Fulminate, then run <code>Application\security\RecoverAdministrator.bat</code>. Choose <strong>reset</strong> and enter your administrator username. Save the temporary password shown and use it to sign in and choose a new password.</>}</p> : null}
        </form>}
      </section>
    </div>
  );
}
