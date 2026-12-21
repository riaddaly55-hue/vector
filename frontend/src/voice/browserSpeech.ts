/**
 * Browser voice (Directive #3 step 4): push-to-talk with the browser's own speech APIs, for setups where the
 * server voice pipeline has no local STT/TTS models (try-it mode in a Codespace).
 *
 * - Speech to text is the Web Speech API's `SpeechRecognition`. In Chrome it sends the audio to the browser
 *   maker's speech service while the button is held, so it is used only after the owner agreed once to a
 *   notice that says so. Nothing listens in the background; the Core gets the words only on release.
 * - Spoken replies use `speechSynthesis` with a voice that runs on this device (`localService`), only for
 *   requests the owner spoke; without such a voice the reply stays text.
 * - Language follows the HUD: Arabic (ar-SA) or English (en-US).
 */

export type SpeechLang = "en" | "ar";
export type BrowserSpeechStatus = "off" | "listening" | "speaking";
export type BrowserSpeechProblem = "mic_denied" | "mic_no_device" | "network" | "no_speech" | "unsupported" | "no_local_voice" | "other";

export interface BrowserSpeechView {
  status: BrowserSpeechStatus;
  /** what the recognizer heard so far in this press (interim then final) */
  heard: string;
  problem: BrowserSpeechProblem | null;
}

export interface BrowserSpeechHooks {
  /** the final transcript of one press, sent as a chat message by the caller */
  onFinal?: (text: string, lang: SpeechLang) => void;
  onMic?: (on: boolean) => void;
  onSpeech?: (active: boolean) => void;
}

interface RecognitionResultLike {
  readonly isFinal: boolean;
  readonly 0: { readonly transcript: string };
}
interface RecognitionEventLike {
  readonly resultIndex: number;
  readonly results: ArrayLike<RecognitionResultLike>;
}
export interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionEventLike) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => RecognitionLike;

interface SpeechWindow {
  SpeechRecognition?: RecognitionCtor;
  webkitSpeechRecognition?: RecognitionCtor;
  speechSynthesis?: SpeechSynthesis;
  SpeechSynthesisUtterance?: typeof SpeechSynthesisUtterance;
  localStorage?: Storage;
}

export const CONSENT_KEY = "vector.browserSpeechConsent";
export const BCP47: Record<SpeechLang, string> = { en: "en-US", ar: "ar-SA" };
/** a spoken reply is read up to this many characters; the full text stays in the conversation */
export const SPOKEN_MAX = 600;

function recognizer(w: SpeechWindow): RecognitionCtor | undefined {
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

export function browserSpeechSupport(w: SpeechWindow = window as unknown as SpeechWindow): { stt: boolean; tts: boolean } {
  return { stt: Boolean(recognizer(w)), tts: Boolean(w.speechSynthesis && w.SpeechSynthesisUtterance) };
}

const PROBLEMS: Record<string, BrowserSpeechProblem> = {
  "not-allowed": "mic_denied",
  "service-not-allowed": "mic_denied",
  "audio-capture": "mic_no_device",
  network: "network",
  "no-speech": "no_speech",
  "language-not-supported": "unsupported",
};

/** Text fit for speaking: markdown marks, code and links removed, cut at a sentence near SPOKEN_MAX. */
export function speakable(text: string): string {
  let t = text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/(^|\s)#+\s*/g, "$1")
    .replace(/[*_~>|]/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (t.length > SPOKEN_MAX) {
    const cut = t.slice(0, SPOKEN_MAX);
    const end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("。"), cut.lastIndexOf("؟ "), cut.lastIndexOf("? "));
    t = end > SPOKEN_MAX / 2 ? cut.slice(0, end + 1) : `${cut}…`;
  }
  return t;
}

export class BrowserSpeech {
  state: BrowserSpeechView = { status: "off", heard: "", problem: null };
  private listeners = new Set<() => void>();
  private rec: RecognitionLike | null = null;
  private finalText = "";
  private lang: SpeechLang = "en";

  constructor(
    private readonly hooks: BrowserSpeechHooks = {},
    private readonly w: SpeechWindow = window as unknown as SpeechWindow,
  ) {}

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private set(patch: Partial<BrowserSpeechView>): void {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((fn) => fn());
  }

  get consented(): boolean {
    try {
      return this.w.localStorage?.getItem(CONSENT_KEY) === "1";
    } catch {
      return false;
    }
  }

  setConsent(on: boolean): void {
    try {
      if (on) this.w.localStorage?.setItem(CONSENT_KEY, "1");
      else this.w.localStorage?.removeItem(CONSENT_KEY);
    } catch {
      /* storage unavailable: consent lasts for this page only */
    }
    this.pageConsent = on;
  }
  private pageConsent = false;

  /** Press: start listening (only after consent). Returns false when it could not start. */
  start(lang: SpeechLang): boolean {
    if (this.rec) return true;
    if (!this.consented && !this.pageConsent) return false;
    const Ctor = recognizer(this.w);
    if (!Ctor) {
      this.set({ problem: "unsupported" });
      return false;
    }
    this.cancelSpeech(); // pressing to talk interrupts a spoken reply
    const rec = new Ctor();
    rec.lang = BCP47[lang];
    rec.continuous = true; // keep listening while the button is held
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    this.lang = lang;
    this.finalText = "";
    rec.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (!r) continue;
        if (r.isFinal) this.finalText += r[0].transcript;
        else interim += r[0].transcript;
      }
      this.set({ heard: `${this.finalText}${interim}`.trim() });
    };
    rec.onerror = (e) => this.set({ problem: PROBLEMS[e.error] ?? "other" });
    rec.onend = () => this.ended(rec);
    this.rec = rec;
    this.set({ status: "listening", heard: "", problem: null });
    this.hooks.onMic?.(true);
    try {
      rec.start();
    } catch {
      this.ended(rec);
      this.set({ problem: "other" });
      return false;
    }
    return true;
  }

  /** Release: stop listening; the recognizer then delivers its last result and ends. */
  stop(): void {
    this.rec?.stop();
  }

  /** Esc or leaving the page: drop the press without sending anything, and stop speaking. */
  abort(): void {
    const rec = this.rec;
    if (rec) {
      rec.onresult = null;
      this.finalText = "";
      this.state = { ...this.state, heard: "" };
      rec.abort();
      this.ended(rec);
    }
    this.cancelSpeech();
  }

  private ended(rec: RecognitionLike): void {
    if (this.rec !== rec) return;
    this.rec = null;
    rec.onresult = rec.onerror = rec.onend = null;
    this.hooks.onMic?.(false);
    const text = (this.finalText || this.state.heard).trim();
    this.finalText = "";
    this.set({ status: "off" });
    if (text) this.hooks.onFinal?.(text, this.lang);
  }

  /** Speak a reply with the browser's speech synthesis. */
  speak(text: string, lang: SpeechLang): boolean {
    const synth = this.w.speechSynthesis;
    const Utterance = this.w.SpeechSynthesisUtterance;
    const said = speakable(text);
    if (!synth || !Utterance || !said || this.rec) return false;
    // only a voice that runs on this device: Chrome's "Google …" voices are network voices that would send
    // the reply's text away, and so can the default voice, so without a local voice the reply stays text
    const voice = synth.getVoices().find((v) => v.localService && v.lang.toLowerCase().startsWith(lang));
    if (!voice) {
      this.set({ problem: "no_local_voice" });
      return false;
    }
    let u: SpeechSynthesisUtterance;
    try {
      u = new Utterance(said);
      u.lang = BCP47[lang];
      u.voice = voice;
    } catch {
      this.set({ problem: "other" });
      return false;
    }
    synth.cancel();
    const done = () => {
      if (this.state.status === "speaking") this.set({ status: "off" });
      this.hooks.onSpeech?.(false);
    };
    u.onend = done;
    u.onerror = done;
    this.set({ status: "speaking", heard: "", problem: null });
    this.hooks.onSpeech?.(true);
    synth.speak(u);
    return true;
  }

  cancelSpeech(): void {
    if (this.state.status === "speaking") {
      this.w.speechSynthesis?.cancel();
      this.set({ status: "off" });
      this.hooks.onSpeech?.(false);
    }
  }

  dispose(): void {
    this.abort();
    this.listeners.clear();
  }
}
