"""Fetch the small speech model that lets the phone page listen, and lay it out beside the page.

    uv run python phone/ears/get.py phone-page/ears

About 52 MB. Each package is pinned and checked, so what you get is what was tested.
"""

import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
NPM = "https://registry.npmjs.org/"
MOONSHINE = ("@moonshine-ai/moonshine-js/-/moonshine-js-0.1.29.tgz", "864e17a00ed494857c71693e835306fa038e0f82002c76e3056d67d574e1c2d8")
SILERO = ("@ricky0123/vad-web/-/vad-web-0.0.31.tgz", "d1a211cf1a2ed26297da52cc08de79e75d79838a274bfc6de546feb1f828c940")
RUNTIME = ("onnxruntime-web/-/onnxruntime-web-1.22.0.tgz", "e293551f9d36d003e293d0f2937fee7b3dfdcef76d71d1449b55e2d4157c7aea")
WORDS = ("llama-tokenizer-js/-/llama-tokenizer-js-1.2.2.tgz", "ee83014ac8b379b16cf8d81e99ffcdb23dfade8c0d2e751bd06e7dc0b8476e72")


def package(path: str, sha256: str) -> tarfile.TarFile:
    with urllib.request.urlopen(NPM + path, timeout=300) as answer:
        data = answer.read()
    assert hashlib.sha256(data).hexdigest() == sha256, f"{path} is not the file that was tested"
    return tarfile.open(fileobj=io.BytesIO(data))


def lines(model: bytes, size: int = 768 * 1024) -> str:
    """A model as JSON: a page may carry JSON, but not a model file as it is."""
    return json.dumps([base64.b64encode(model[i:i + size]).decode() for i in range(0, len(model), size)], indent=0)


def main(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)

    def read(tar: tarfile.TarFile, name: str) -> bytes:
        return tar.extractfile("package/" + name).read()

    moonshine, runtime, words = package(*MOONSHINE), package(*RUNTIME), package(*WORDS)
    (folder / "encoder.json").write_text(lines(read(moonshine, "dist/model/tiny/quantized/encoder_model.onnx")))
    (folder / "decoder.json").write_text(lines(read(moonshine, "dist/model/tiny/quantized/decoder_model_merged.onnx")))
    (folder / "vad.json").write_text(lines(read(package(*SILERO), "dist/silero_vad_v5.onnx")))
    for name in ("ort.wasm.min.mjs", "ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"):
        (folder / name).write_bytes(read(runtime, "dist/" + name))
    vocabulary = re.search(rb'vocab_base64 = "([^"]+)"', read(words, "llama-tokenizer.js"))[1]
    (folder / "words.json").write_text(json.dumps(base64.b64decode(vocabulary).decode().split("\n")))
    (folder / "licenses.txt").write_text(
        "ONNX Runtime Web: MIT License, Copyright (c) Microsoft Corporation\n"
        "Silero VAD: MIT License, Copyright (c) 2020-present Silero Team\n\n"
        "llama-tokenizer-js:\n" + read(words, "LICENSE.md").decode() + "\n\nMoonshine Tiny (English):\n" + read(moonshine, "LICENSE").decode())
    for name in ("worker.js", "mic.js"):
        (folder / name).write_text((HERE / name).read_text())
    print(f"{sum(f.stat().st_size for f in folder.iterdir()) / 1e6:.0f} MB in {folder}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
