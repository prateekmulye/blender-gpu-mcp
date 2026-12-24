"""Make src/sense.bin, the table of word meanings behind find_tools, from an open model.

    python3 scripts/sense.py FOLDER_WITH_potion-base-8M

The model is minishlab/potion-base-8M (MIT, https://huggingface.co/minishlab/potion-base-8M): one
vector for each of 29,528 pieces of English words, nothing else. This keeps the pieces made of
plain letters and digits, turns 256 numbers a piece into the 128 that say most, and stores each
in one byte. Needs numpy. The server needs neither this script nor the internet."""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

KEEP = 128
MODEL = "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2"


def main():
    folder = Path(sys.argv[1])
    raw = (folder / "model.safetensors").read_bytes()
    found = hashlib.sha256(raw).hexdigest()
    if found != MODEL:
        sys.exit(f"this is not the model src/sense.bin was made from: sha256 {found}")
    size = struct.unpack("<Q", raw[:8])[0]
    about = json.loads(raw[8 : 8 + size])["embeddings"]
    assert about["dtype"] == "F32"
    a, b = about["data_offsets"]
    table = np.frombuffer(raw[8 + size + a : 8 + size + b], "<f4").reshape(about["shape"])
    vocab = json.loads((folder / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
    words = sorted(w for w in vocab if re.fullmatch(r"(##)?[a-z0-9]+", w))
    rows = table[[vocab[w] for w in words]].astype(np.float64)
    axes = np.linalg.eigh(np.cov(rows, rowvar=False))[1][:, ::-1][:, :KEEP]
    axes *= np.sign(axes[np.abs(axes).argmax(0), range(KEEP)])  # one choice of sign, so the file is always the same
    small = rows @ axes
    scale = np.abs(small).max(1, keepdims=True) / 127
    out = Path(__file__).resolve().parents[1] / "src" / "sense.bin"
    text = "\n".join(words).encode()
    out.write_bytes(struct.pack("<III", len(words), KEEP, len(text)) + text + scale.astype("<f4").tobytes() + np.round(small / scale).astype(np.int8).tobytes())
    print(f"{len(words)} pieces of words, {out.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
