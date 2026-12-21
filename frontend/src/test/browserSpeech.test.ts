import { BrowserSpeech, browserSpeechSupport, CONSENT_KEY, speakable, SPOKEN_MAX, type RecognitionLike } from "../voice/browserSpeech";

class FakeRecognition implements RecognitionLike {
  static last: FakeRecognition | null = null;
  lang = "";
  continuous = false;
  interimResults = false;
  maxAlternatives = 0;
  onresult: RecognitionLike["onresult"] = null;
  onerror: RecognitionLike["onerror"] = null;
  onend: RecognitionLike["onend"] = null;
  started = false;
  constructor() {
    FakeRecognition.last = this;
  }
  start() {
    this.started = true;
  }
  stop() {
    this.onend?.();
  }
  abort() {
    this.onend?.();
  }
  hear(text: string, isFinal: boolean) {
    this.onresult?.({ resultIndex: 0, results: [{ isFinal, 0: { transcript: text } }] });
  }
}

class FakeUtterance {
  lang = "";
  voice: unknown = null;
  onend: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public text: string) {}
}

let voices: { lang: string; name: string; localService: boolean }[] = [];

function setup(consent = true) {
  voices = [{ lang: "en-US", name: "Google US English", localService: false }, { lang: "ar-SA", name: "Arabic", localService: true }, { lang: "en-US", name: "English", localService: true }];
  const store = new Map<string, string>(consent ? [[CONSENT_KEY, "1"]] : []);
  const spoken: FakeUtterance[] = [];
  const synth = {
    speak: (u: FakeUtterance) => spoken.push(u),
    cancel: vi.fn(),
    getVoices: () => voices,
  };
  const w = {
    webkitSpeechRecognition: FakeRecognition,
    speechSynthesis: synth,
    SpeechSynthesisUtterance: FakeUtterance,
    localStorage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => store.set(k, v), removeItem: (k: string) => store.delete(k) },
  };
  const finals: [string, string][] = [];
  const mic: boolean[] = [];
  const speech: boolean[] = [];
  const s = new BrowserSpeech(
    { onFinal: (t, l) => finals.push([t, l]), onMic: (on) => mic.push(on), onSpeech: (on) => speech.push(on) },
    w as never,
  );
  return { s, finals, mic, speech, spoken, synth, store };
}

describe("browser voice (push-to-talk)", () => {
  it("detects the browser's speech APIs", () => {
    expect(browserSpeechSupport({ webkitSpeechRecognition: FakeRecognition } as never)).toEqual({ stt: true, tts: false });
    expect(browserSpeechSupport({} as never)).toEqual({ stt: false, tts: false });
  });

  it("does not listen before the owner agreed to the notice", () => {
    const { s, mic } = setup(false);
    FakeRecognition.last = null;
    expect(s.start("en")).toBe(false);
    expect(FakeRecognition.last as FakeRecognition | null).toBeNull();
    expect(mic).toEqual([]);
    s.setConsent(true);
    expect(s.start("en")).toBe(true);
    expect((FakeRecognition.last as FakeRecognition | null)?.started).toBe(true);
  });

  it("listens only while held, shows what it hears, and sends the words once on release", () => {
    const { s, finals, mic } = setup();
    s.start("ar");
    const rec = FakeRecognition.last!;
    expect(rec.lang).toBe("ar-SA");
    expect(rec.continuous).toBe(true);
    expect(s.state.status).toBe("listening");
    rec.hear("احسب", false);
    expect(s.state.heard).toBe("احسب");
    rec.hear("احسب انحناء العارضة", true);
    expect(finals).toEqual([]); // nothing is sent while the button is held
    s.stop();
    expect(finals).toEqual([["احسب انحناء العارضة", "ar"]]);
    expect(s.state.status).toBe("off");
    expect(mic).toEqual([true, false]);
  });

  it("Esc drops a press without sending it", () => {
    const { s, finals } = setup();
    s.start("en");
    FakeRecognition.last!.hear("unlock the front door", true);
    s.abort();
    expect(finals).toEqual([]);
    expect(s.state.status).toBe("off");
  });

  it("names a refused microphone and an unreachable speech service", () => {
    const { s } = setup();
    s.start("en");
    FakeRecognition.last!.onerror?.({ error: "not-allowed" });
    expect(s.state.problem).toBe("mic_denied");
    s.stop();
    s.start("en");
    FakeRecognition.last!.onerror?.({ error: "network" });
    expect(s.state.problem).toBe("network");
  });

  it("speaks a reply in the request's language and stops when the owner presses to talk", () => {
    const { s, spoken, speech, synth } = setup();
    expect(s.speak("**Deflection** is `1.67 mm`.", "en")).toBe(true);
    expect(spoken[0]!.text).toBe("Deflection is 1.67 mm.");
    expect(spoken[0]!.lang).toBe("en-US");
    expect(s.state.status).toBe("speaking");
    s.start("en"); // barge-in
    expect(synth.cancel).toHaveBeenCalled();
    expect(s.state.status).toBe("listening");
    expect(speech).toEqual([true, false]);
  });

  it("speaks only with a voice that runs on this device; otherwise the reply stays text", () => {
    const { s, spoken } = setup();
    expect(s.speak("Done.", "en")).toBe(true);
    expect((spoken[0]!.voice as { name: string }).name).toBe("English"); // not the network voice listed first
    voices = voices.filter((v) => v.lang !== "ar-SA");
    expect(s.speak("تم.", "ar")).toBe(false);
    expect(s.state.problem).toBe("no_local_voice");
    expect(spoken).toHaveLength(1);
  });

  it("keeps spoken replies short and readable", () => {
    const long = `${"A sentence about beams. ".repeat(60)}`;
    const said = speakable(long);
    expect(said.length).toBeLessThanOrEqual(SPOKEN_MAX);
    expect(said.endsWith(".")).toBe(true);
    expect(speakable("See [the paper](https://example.org) ```code``` # Title")).toBe("See the paper Title");
  });
});
