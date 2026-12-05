"""Optional: export the query encoder to ONNX so a server can run dense retrieval
with onnxruntime + tokenizers + numpy instead of torch + sentence-transformers.

    ..\\.venv\\Scripts\\python s08_onnx.py

Writes data/index/onnx/{model.onnx, tokenizer.json} (int8 weights; CLS pooling and
L2 normalisation are part of the graph). Run after s07_embed.py with the same
model: the corpus vectors come from s07, only queries are encoded with this file.
The script checks that ONNX query vectors retrieve the same corpus rows as the
original model before keeping the result.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import numpy as np

from kb.config import INDEX

OUT = INDEX / "onnx"
PREFIX = "为这个句子生成表示以用于检索相关文章："
PROBES = [
    "双鉴楼这个名字是怎么来的", "傅增湘和张元济因为哪些书打过交道", "《乐府诗集》失火那天书在哪里", "傅增湘一生校了多少书",
    "宋本扬子法言是怎么合璧的", "1917年天津大水", "海源阁遗书散出", "百衲本史记选底本", "道藏影印订购", "藏园群书进入北京图书馆",
    "史料侦探怎么玩", "永乐大典六册的归宿", "傅增湘任教育总长", "赵万里与傅增湘", "鹤林玉露信札写于哪一年", "外库书有多少册",
]


def main():
    import onnxruntime as ort
    import torch
    from modelscope import snapshot_download
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from sentence_transformers import SentenceTransformer
    from tokenizers import Tokenizer

    meta = json.loads((INDEX / "embeddings_ids.json").read_text(encoding="utf-8"))
    path = snapshot_download(meta["model"])
    st = SentenceTransformer(path, device="cpu")
    bert = st[0].auto_model.eval()

    class Encoder(torch.nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, input_ids, attention_mask, token_type_ids):
            cls = self.m(input_ids=input_ids, attention_mask=attention_mask, token_type_ids=token_type_ids).last_hidden_state[:, 0]
            return torch.nn.functional.normalize(cls, dim=-1)

    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy(f"{path}/tokenizer.json", OUT / "tokenizer.json")
    tok = Tokenizer.from_file(str(OUT / "tokenizer.json"))
    tok.enable_truncation(128)
    vecs = np.load(INDEX / "embeddings.npy").astype("float32")
    ref = st.encode([PREFIX + q for q in PROBES], normalize_embeddings=True)

    def check(model: Path):
        sess = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        cos, overlap = [], []
        for q, r in zip(PROBES, ref):
            e = tok.encode(PREFIX + q)
            feed = {"input_ids": np.array([e.ids], np.int64), "attention_mask": np.array([e.attention_mask], np.int64),
                    "token_type_ids": np.array([e.type_ids], np.int64)}
            v = sess.run(None, feed)[0][0]
            cos.append(float(v @ r))
            a, b = set((vecs @ v).argsort()[::-1][:30]), set((vecs @ r).argsort()[::-1][:30])
            overlap.append(len(a & b) / 30)
        print(f"{model.name}: {model.stat().st_size / 1e6:.1f} MB | cosine vs original min {min(cos):.4f} mean {np.mean(cos):.4f}"
              f" | top-30 overlap min {min(overlap):.2f} mean {np.mean(overlap):.2f}")
        return min(cos) >= 0.995 and np.mean(overlap) >= 0.95

    # onnx shape inference cannot open non-ASCII paths on Windows, so build in the temp dir.
    with tempfile.TemporaryDirectory() as tmp:
        fp32, int8 = Path(tmp) / "fp32.onnx", Path(tmp) / "int8.onnx"
        dummy = st.tokenizer(["示例", "一个更长一些的示例句子，用来让导出的图带上填充掩码"], padding=True, return_tensors="pt")
        torch.onnx.export(Encoder(bert), (dummy["input_ids"], dummy["attention_mask"], dummy["token_type_ids"]), str(fp32),
                          input_names=["input_ids", "attention_mask", "token_type_ids"], output_names=["embedding"],
                          dynamic_axes={k: {0: "batch", 1: "seq"} for k in ("input_ids", "attention_mask", "token_type_ids")} | {"embedding": {0: "batch"}},
                          opset_version=17, dynamo=False)
        quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8)
        keep = int8 if check(int8) else fp32 if check(fp32) else None
        if keep is None:
            raise SystemExit("ONNX encoder drifts too far from the original model; not keeping it")
        shutil.move(str(keep), OUT / "model.onnx")
        print(f"kept {keep.name}")


if __name__ == "__main__":
    main()
