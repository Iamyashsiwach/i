"use strict";
// Hearing and speaking. Inside Claude, the voice and the microphone are the capabilities `tts` and
// `dictation`, wherever the app this page is open in has them. Everywhere else the browser's own voice
// reads aloud, and speaking is left to the microphone key on the phone's keyboard.
const Voice = (() => {
  const YOU = "rounded", THEM = ["buttery", "airy", "glassy"], KEY = "multiverse-aloud";
  const QUIET = ["stopped", "viewer_stopped", "hidden", "dismissed", "not_granted"];  // the person's own doing, so no error
  const own = globalThis.speechSynthesis;
  let tts = null, mic = null, refused = false;
  let reading = null;  // what is being read aloud now
  let ear = null;      // { box, was, said }: the text box being spoken into, and its words before and since
  let aloud = false;
  try { aloud = localStorage.getItem(KEY) === "1"; } catch { /* storage is off */ }

  const changed = () => dispatchEvent(new Event("voice"));  // app.js updates its buttons
  const use = (name) => Promise.resolve(globalThis.claude?.use?.(name)).catch(() => null);
  const join = (...parts) => parts.map((x) => x.trim()).filter(Boolean).join(" ");

  own?.addEventListener?.("voiceschanged", changed);
  use("tts").then((x) => { tts = x; if (x) changed(); });
  use("dictation").then((x) => {
    if (!x) return;
    mic = x;
    const show = (now = "") => { ear.box.value = join(ear.was, ear.said, now).slice(0, ear.box.maxLength); };
    mic.onPartial(({ text }) => { if (ear) show(text); });
    mic.onFinal(({ text }) => { if (ear) { ear.said = join(ear.said, text); show(); } });
    mic.onState(({ state }) => { if (state === "idle") deaf(); });
    changed();
  });

  const readOwn = (lines) => new Promise((done, fail) => {
    own.cancel();
    reading.kept = lines.map(({ you, say }) => {  // kept, or Chrome may throw them away before they are read
      const x = Object.assign(new SpeechSynthesisUtterance(say), { pitch: you ? 1.2 : 0.8 });
      x.onerror = (e) => fail({ code: ["canceled", "interrupted"].includes(e.error) ? "stopped" : e.error });
      return x;
    });
    reading.kept.at(-1).onend = done;
    for (const x of reading.kept) own.speak(x);
  });

  /** Reads lines aloud, each { you, person, say }, in a different voice for each side. */
  async function read(lines) {
    if (ear) await finish();
    const mine = reading = {};
    changed();
    try {
      await (tts ? tts.speak(lines.map(({ you, person, say }) => ({ text: say.slice(0, 2000), voice: you ? YOU : THEM[person % THEM.length] }))) : readOwn(lines));
    } catch (e) {
      if (reading !== mine) return;  // something else took over
      if (e?.code === "not_granted") refused = true;
      if (!QUIET.includes(e?.code)) throw new Error(e?.code === "rate_limited" ? "The voice has reached a limit. Try again in a while." : "Reading aloud didn't work this time.");
    } finally {
      if (reading === mine) { reading = null; changed(); }
    }
  }

  function hush() {
    if (!reading) return;
    reading = null;
    own?.cancel();
    Promise.resolve(tts?.stop()).catch(() => {});
    changed();
  }

  /** Call straight from a tap. What is said is added to the box as it is heard. */
  async function listen(box) {
    hush();
    ear = { box, was: box.value, said: "" };
    box.readOnly = true;  // typing at the same time would be overwritten
    try {
      const started = mic.start();
      changed();
      await started;
    } catch (e) {
      if (e?.code === "not_granted") mic = null;  // they said no, so don't offer it again
      deaf();
      changed();
      if (!QUIET.includes(e?.code)) throw new Error("The microphone didn't work. Type your line, or try again.");
    }
  }

  function deaf() {
    if (!ear) return;
    ear.box.readOnly = false;
    ear = null;
    changed();
  }

  /** Stop listening, but wait for the last words. */
  async function finish() {
    if (!ear) return;
    try { await mic.stop(); } catch { /* what was heard so far stays */ }
    deaf();
  }

  return {
    read, hush, listen, finish,
    stop() { hush(); finish(); },
    /** iPhones only let a page speak later if it "spoke" during a tap. */
    warmUp(anyway = false) { if ((aloud || anyway) && !tts && !reading) own?.speak(new SpeechSynthesisUtterance("")); },
    get canRead() { return !refused && Boolean(tts || own?.getVoices().length); },
    get canListen() { return Boolean(mic); },
    get reading() { return Boolean(reading); },
    get listening() { return Boolean(ear); },
    get aloud() { return aloud; },
    set aloud(on) {
      aloud = on;
      try { localStorage.setItem(KEY, on ? "1" : ""); } catch { /* storage is off */ }
      if (!on) hush();
    },
  };
})();
