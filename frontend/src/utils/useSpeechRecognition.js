import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Browser speech-to-text (Web Speech API) as a React hook.
 *
 * It NEVER sends anything: it only reports transcript text through `onText`, which the
 * caller puts into the search box. The user reviews/edits it and presses Send themselves.
 *
 * onText(fullText, { final }) — fullText = text that was already in the box + what was heard.
 */
const ERRORS = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings, then try again.",
  "service-not-allowed": "Microphone access is blocked. Allow it in your browser's site settings, then try again.",
  "no-speech": "I didn't hear anything. Tap the mic and try again.",
  "audio-capture": "No microphone was found on this device.",
  network: "Voice input needs an internet connection. Please try again.",
  "language-not-supported": "This language isn't supported for voice input.",
};

export function useSpeechRecognition({ lang = "en-IN", onText } = {}) {
  const Ctor = typeof window !== "undefined" ? window.SpeechRecognition || window.webkitSpeechRecognition : null;
  const supported = Boolean(Ctor) && (typeof window === "undefined" || window.isSecureContext !== false);

  const [listening, setListening] = useState(false);
  const [error, setError] = useState("");
  const recRef = useRef(null);
  const baseRef = useRef("");
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  const stop = useCallback(() => {
    try { recRef.current?.stop(); } catch { /* already stopped */ }
  }, []);

  const start = useCallback((currentText = "") => {
    if (!Ctor || recRef.current) return;
    setError("");
    baseRef.current = currentText.trim();

    const rec = new Ctor();
    rec.lang = lang;
    rec.interimResults = true;   // show words live while speaking
    rec.continuous = false;      // stops by itself after a pause
    rec.maxAlternatives = 1;

    rec.onstart = () => setListening(true);
    rec.onresult = (event) => {
      let finalText = "";
      let interim = "";
      for (let i = 0; i < event.results.length; i += 1) {
        const r = event.results[i];
        if (r.isFinal) finalText += r[0].transcript;
        else interim += r[0].transcript;
      }
      const heard = `${finalText} ${interim}`.replace(/\s+/g, " ").trim();
      const full = [baseRef.current, heard].filter(Boolean).join(" ");
      onTextRef.current?.(full, { final: !interim });
    };
    rec.onerror = (event) => {
      if (event.error === "aborted") return;
      setError(ERRORS[event.error] || "Voice input failed. Please try again or type your message.");
    };
    rec.onend = () => {
      recRef.current = null;
      setListening(false);
    };

    recRef.current = rec;
    try {
      rec.start();
    } catch {
      recRef.current = null;
      setListening(false);
      setError("Couldn't start the microphone. Please try again.");
    }
  }, [Ctor, lang]);

  // Never leave the mic open after unmount.
  useEffect(() => () => {
    try { recRef.current?.abort(); } catch { /* noop */ }
    recRef.current = null;
  }, []);

  return { supported, listening, error, clearError: () => setError(""), start, stop };
}
