// Hears speech and writes it down on this device: the sound never leaves it.
// Silero finds where talking starts and stops. Moonshine Tiny turns each phrase into words.
import * as ort from "./ort.wasm.min.mjs";

const MS = 32;          // one frame
const PHRASE = 400;     // a pause this long, and the phrase is written down
const TURN = 1500;      // a pause this long, and you have finished. Longer is more patient, shorter is quicker
const UNFINISHED = 3000;  // the same, after words that nobody ends on
const MORE = /\b(and|but|because|or|if|when|the|an?|my|your|our|to|is|was|um+|uh+|er+|erm|hm+)\W*$/i;
const LONGEST = 20000;  // of one phrase, for someone who never pauses
const SHORTEST = 130;   // of voice in a phrase. Less is a cough or a click
const WORDY = 400;      // of voice that gave no words. More, and it is worth asking again
const START = 1, END = 2;  // Moonshine's marks around a sentence

let vad, encoder, decoder, words, loaded = 0;

/** A file from beside this one, kept in the browser after the first time where that is allowed. */
async function get(name) {
  const key = "https://ears.invalid/1/" + name;  // raise the number when a file changes
  let store = null;
  try { store = await caches.open("multiverse-ears"); } catch { /* not allowed here, so it downloads each time */ }
  const kept = await store?.match(key);
  if (kept) return kept.arrayBuffer();
  const answer = await fetch(new URL(name, import.meta.url));
  if (!answer.ok) throw new Error(`${name}: ${answer.status}`);
  const parts = [];
  for (let reader = answer.body.getReader(), x; !(x = await reader.read()).done;) {
    parts.push(x.value);
    loaded += x.value.length;
    postMessage({ loaded });
  }
  const bytes = await new Blob(parts).arrayBuffer();
  store?.put(key, new Response(bytes)).catch(() => {});  // no room: it still works
  return bytes;
}

const json = async (name) => JSON.parse(new TextDecoder().decode(await get(name)));

/** A page can't carry a model as it is, so get.py wrote it as lines of base64. */
async function model(name) {
  const parts = (await json(name)).map((line) => {
    const raw = atob(line), bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes;
  });
  return ort.InferenceSession.create(new Uint8Array(await new Blob(parts).arrayBuffer()));
}

async function load() {
  ort.env.wasm.numThreads = 1;
  ort.env.wasm.wasmBinary = await get("ort-wasm-simd-threaded.wasm");
  [vad, encoder, decoder, words] = [await model("vad.json"), await model("encoder.json"), await model("decoder.json"), await json("words.json")];
  fresh(0);
  postMessage({ ready: true });
}

const tensor = (type, data, shape) => new ort.Tensor(type, data, shape);
const int = (x) => BigInt64Array.of(BigInt(x));

/** How sure Silero is, from 0 to 1, that this frame holds a voice. */
async function voice(frame) {
  const input = new Float32Array(64 + 512);  // it also wants the end of the frame before
  input.set(ear.before);
  input.set(frame, 64);
  ear.before = frame.slice(-64);
  const out = await vad.run({ input: tensor("float32", input, [1, input.length]), state: ear.memory, sr: tensor("int64", int(16000), []) });
  ear.memory = out.stateN;
  return out.output.data[0];
}

/** The words in a stretch of sound. */
async function write(frames) {
  const sound = new Float32Array(frames.length * 512);
  frames.forEach((x, i) => sound.set(x, i * 512));
  const { last_hidden_state } = await encoder.run({ input_values: tensor("float32", sound, [1, sound.length]) });
  const past = {}, bytes = [];
  for (const name of decoder.inputNames) if (name.startsWith("past")) past[name] = tensor("float32", new Float32Array(0), [0, 8, 1, 36]);
  let word = START;
  for (let i = 0; i < sound.length / 16000 * 6; i++) {  // nobody says more than 6 word pieces a second, but a confused model does
    const out = await decoder.run({ input_ids: tensor("int64", int(word), [1, 1]), encoder_hidden_states: last_hidden_state, use_cache_branch: tensor("bool", [i > 0], [1]), ...past });
    const odds = out.logits.data;
    word = 0;
    for (let j = 1; j < odds.length; j++) if (odds[j] > odds[word]) word = j;
    if (word === END) break;
    const piece = words[word] ?? "", raw = /^<0x(..)>$/.exec(piece);
    if (raw) bytes.push(parseInt(raw[1], 16));
    else bytes.push(...new TextEncoder().encode(piece.replaceAll("▁", " ")));
    for (const name in past) if (!i || name.includes("decoder")) past[name] = out[name.replace("past_key_values", "present")];
  }
  const text = new TextDecoder().decode(new Uint8Array(bytes)).trim();
  return /[\p{L}\p{N}]/u.test(text) ? text : "";
}

let ear;
function fresh(turn) {
  ear = { turn, frames: [], talking: false, voiced: 0, quiet: 0, said: "", lost: 0, before: new Float32Array(64), memory: tensor("float32", new Float32Array(256), [2, 1, 128]) };
}

async function hear(frame) {
  const speaking = await voice(frame) > (ear.talking ? 0.35 : 0.5), tell = (x) => postMessage({ turn: ear.turn, ...x });
  ear.quiet = speaking ? 0 : ear.quiet + MS;
  ear.frames.push(frame);
  if (speaking) {
    ear.voiced += MS;
    if (!ear.talking) tell({ talking: true });
    ear.talking = true;
  }
  if (!ear.talking) {
    if (ear.frames.length > 10) ear.frames.shift();  // keep a little from before the voice, or the first sound is lost
  } else if (ear.quiet >= PHRASE || ear.frames.length * MS >= LONGEST) {
    const { frames, voiced } = ear;
    Object.assign(ear, { frames: [], talking: false, voiced: 0 });
    const text = voiced >= SHORTEST ? await write(frames) : "";
    if (!text) ear.lost += voiced;
    ear.said = `${ear.said} ${text}`.trim();
    tell({ heard: ear.said });
  }
  if (!ear.talking && ear.quiet >= (MORE.test(ear.said) ? UNFINISHED : TURN) && (ear.said || ear.lost >= WORDY)) {
    tell({ said: ear.said });
    ear.said = "";
    ear.lost = 0;
  }
}

// One thing at a time. Sound that arrives while a phrase is being written down waits its turn.
let queue = load().catch((e) => { postMessage({ failed: String(e?.message ?? e) }); throw e; });
queue.catch(() => {});
onmessage = ({ data }) => {
  queue = queue.then(() => (data.fresh ? fresh(data.fresh) : hear(data)));
  queue.catch((e) => postMessage({ failed: String(e?.message ?? e) }));
};
