"use strict";
// The page's side of listening: the microphone, and the worker that writes down what it hears.
const Ears = (() => {
  const MB = 52, PATIENCE = 180000;  // the download, and how long nobody may speak
  let worker = null, loading = null, progress = null, context = null, stream = null, meter = null;
  const ELSEWHERE = "Pages can't use the microphone inside the Claude app. Copy this page's link, paste it into Safari or Chrome, and sign in to Claude there.";
  let hearing = null;  // the turn being listened to: { now, done, fail, timer }
  let turn = 0;
  const OFF = "The microphone was turned off, so the call ended.";

  function load() {
    loading ??= new Promise((done, fail) => {
      const failed = (why) => {
        console.warn("Speech model:", why);
        worker?.terminate();
        worker = loading = null;  // so that the next tap tries again
        const error = new Error("The speech model didn't load. Check your connection and try again.");
        fail(error);
        hearing?.fail(error);
      };
      worker = new Worker("ears/worker.js", { type: "module" });
      worker.onerror = (e) => failed(e.message);
      worker.onmessage = ({ data }) => {
        if (data.failed) return failed(data.failed);
        if (data.ready) return done();
        if (data.loaded) return progress?.(Math.min(MB, Math.round(data.loaded / 1e6)), MB);
        if (!hearing || data.turn !== turn) return;  // left over from an earlier turn
        wait();
        if (data.said !== undefined) hearing.done(data.said);
        else hearing.now(data.heard, Boolean(data.talking));
      };
    });
    return loading;
  }

  function wait() {
    clearTimeout(hearing.timer);
    hearing.timer = setTimeout(hearing.fail, PATIENCE, new Error("Nobody spoke for 3 minutes, so the call ended."));
  }

  /** Call straight from a tap: a phone keeps sound that starts later silent. */
  function wake() { context ??= new AudioContext(); }

  /** Resolves once it can hear, however long the first download takes. */
  async function open(onProgress) {
    progress = onProgress;
    wake();
    const mine = context;
    let sound;
    try {
      sound = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch (e) {
      close();
      if (e.name === "NotFoundError") throw new Error("No microphone was found.");
      throw new Error("The microphone is blocked. If you just allowed it, wait for the page to come back and tap again. " + ELSEWHERE);
    }
    if (context !== mine) return sound.getTracks().forEach((x) => x.stop());  // hung up while being asked
    stream = sound;
    stream.getTracks()[0].onended = () => hearing?.fail(new Error(OFF));
    mine.onstatechange = () => { if (context === mine && mine.state !== "running") mine.resume().catch(() => {}); };  // another app's sound can pause it
    await mine.audioWorklet.addModule("ears/mic.js");
    if (context !== mine) return;
    const mic = new AudioWorkletNode(mine, "mic");
    mic.port.onmessage = ({ data }) => { if (hearing) worker?.postMessage(data, [data.buffer]); };
    const source = mine.createMediaStreamSource(stream);
    source.connect(mic).connect(mine.destination);  // silent, but unconnected it may not run
    source.connect(meter = mine.createAnalyser());
    meter.fftSize = 512;
    await load();
  }

  /**
   * What the person says next, up to the pause that ends it. "" if there was a voice but no words, null if the call is closed.
   * `now(text, talking)` follows along.
   */
  async function hear(now) {
    await load();  // again, if it stopped working since the last turn
    if (!stream) return null;
    if (stream.getTracks()[0].readyState === "ended") throw new Error(OFF);  // it may have gone while nobody was listening
    context.resume().catch(() => {});  // a phone may have paused it
    worker.postMessage({ fresh: ++turn });
    return new Promise((done, fail) => {
      hearing = { now, done, fail };
      wait();
    }).finally(() => {
      clearTimeout(hearing.timer);
      hearing = null;
    });
  }

  /** Ends the turn being listened to as if this had been said. */
  const say = (text) => hearing?.done(text);

  /** Lets go of the microphone. The model stays loaded for the next call. */
  function close() {
    hearing?.done(null);
    stream?.getTracks().forEach((x) => x.stop());
    context?.close().catch(() => {});
    stream = context = meter = null;
  }

  const ONES = "one two three four five six seven eight nine".split(" ");
  const TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
  const TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
  const TIMES = { hundred: 100, thousand: 1e3, million: 1e6 };

  /**
   * "Twelve percent" as "12 percent", because the rest of the app looks for digits. Small numbers stay words unless they are an amount:
   * "two more projects" asks for nothing.
   */
  // ponytail: whole numbers in English only. "Twelve and a half" keeps its "and a half"; teach it fractions if people haggle over them.
  function digits(text, unit) {
    const any = (list) => `(?:${list.join("|")})`;
    const below100 = `(?:${any(TENS)}(?:[ -]${any(ONES)})?|${any(TEENS)}|${any(ONES)})`;
    const below1000 = `(?:(?:a|${below100}) hundred(?: (?:and )?${below100})?|${below100})`;
    const thousands = `(?:(?:a|${below1000}) thousand(?: ${below1000})?|${below1000})`;
    const number = `(?:(?:a|${below1000}) million(?: ${thousands})?|${thousands})`;
    const units = ["percent", "per cent", "dollars?", ...(/^\s*[a-z]+\s*$/i.test(unit ?? "") ? [unit.trim()] : [])];
    return text.replace(new RegExp(`\\b${number}\\b`, "gi"), (found, at) => {
      let total = 0, part = 0;
      for (const word of found.toLowerCase().split(/[ -]/)) {
        if (ONES.includes(word)) part += ONES.indexOf(word) + 1;
        else if (TEENS.includes(word)) part += TEENS.indexOf(word) + 10;
        else if (TENS.includes(word)) part += (TENS.indexOf(word) + 2) * 10;
        else if (word === "hundred") part = (part || 1) * 100;
        else if (word in TIMES) { total += (part || 1) * TIMES[word]; part = 0; }
      }
      total += part;
      return total >= 10 || new RegExp(`^ ${any(units)}\\b`, "i").test(text.slice(at + found.length)) ? total : found;
    });
  }

  return {
    wake, open, hear, say, close, digits,
    /** How loud it is right now, from 0 to 1, so that the page can show that it hears you. */
    get level() {
      if (!meter) return 0;
      const wave = new Float32Array(meter.fftSize);
      meter.getFloatTimeDomainData(wave);
      return Math.min(1, Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length) * 6);
    },
    possible: Boolean(navigator.mediaDevices?.getUserMedia && globalThis.AudioWorkletNode && globalThis.Worker && globalThis.WebAssembly),
    /** Why it probably won't work here, if so. An app's built-in browser gives itself away by what it calls itself. */
    get blocked() {
      const name = navigator.userAgent ?? "";
      return !this.possible || /; wv\)/.test(name) || (/iPhone|iPad/.test(name) && !/Safari\//.test(name)) ? ELSEWHERE : "";
    },
  };
})();
