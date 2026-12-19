"""Pinned CPU encoder. Only the explicit setup command downloads weights."""

import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
VERSION = f"{MODEL}@{REVISION}:symbols-v1"
ROOT = Path(os.environ.get("CODEVERDICT_MODELS", Path.home() / ".cache/codeverdict")) / REVISION


def setup():
    for name in ("tokenizer.json", "onnx/model.onnx"):
        hf_hub_download(MODEL, name, revision=REVISION, local_dir=ROOT)


class Encoder:
    version = VERSION

    def __init__(self):
        self.tokens = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tokens.no_truncation()
        self.tokens.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(str(ROOT / "onnx/model.onnx"), options,
                                            providers=["CPUExecutionProvider"])

    def count(self, text: str) -> int:
        return len(self.tokens.encode(text).ids)

    def encode(self, texts: list[str]) -> list[list[float]]:
        batch = self.tokens.encode_batch(texts)
        ids = np.array([t.ids for t in batch], dtype=np.int64)
        if ids.shape[1] > 256:
            raise ValueError("Embedding input exceeds 256 tokens")
        mask = np.array([t.attention_mask for t in batch], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        feed = {i.name: inputs[i.name] for i in self.session.get_inputs()}
        states = self.session.run(None, feed)[0]
        pooled = (states * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        if pooled.shape != (len(batch), 384) or not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("Invalid embedding")
        return (pooled / norms).tolist()
