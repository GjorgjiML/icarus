# Icarus Pango addition — Apache-2.0
"""Run the comms model in its own process: one GGUF, loaded once, answering JSON requests on stdin.

argv: model_path n_ctx gpu_layers seed

stdout carries protocol lines only. The first is {"ready": true, "nCtx", "gpuLayers", "seconds"} or
{"ready": false, "error"}. Then one line per request: {"id", "text", "finish", "promptTokens",
"completionTokens", "seconds"} or {"id", "error"}.
stdin: {"id", "messages": [...], "schema": {...}, "maxTokens": n}. EOF ends the process.

llama.cpp prints from C, so fd 1 is pointed at stderr before the library loads and the protocol keeps a
copy of the original stdout.

Decoding is greedy (temperature 0) under the JSON-schema grammar. llama-cpp-python's chat completion runs the
grammar over the whole vocabulary at every step, which costs about 80 ms a token with Qwen's 152k tokens.
`JsonGenerator` checks the top token alone first and runs the full grammar only when that token is rejected,
the way llama.cpp's own sampler does. For greedy decoding the output is the same token for token.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import sys
import time
from typing import Any, TextIO


def _protocol_stream() -> TextIO:
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return out


def _send(out: TextIO, payload: dict[str, Any]) -> None:
    out.write(json.dumps(payload, ensure_ascii=False) + "\n")
    out.flush()


def load(path: str, n_ctx: int, gpu_layers: int, seed: int):
    # The Vulkan build (Ryzen and Intel graphics) loads vulkan-1.dll from the driver.
    # CUDA DLL registration is only for the NVIDIA wheel.
    if gpu_layers != 0 and os.environ.get("PANGO_LLM_BACKEND") != "vulkan":
        from pango_sidecar.pipeline.asr import register_cuda_dlls

        register_cuda_dlls()
    from llama_cpp import Llama

    return Llama(model_path=path, n_ctx=n_ctx, n_gpu_layers=gpu_layers, seed=seed, n_batch=512, verbose=False)


class JsonGenerator:
    """Greedy decoding constrained by a JSON schema, reusing the KV cache for the shared prompt prefix."""

    def __init__(self, llm) -> None:
        import llama_cpp
        from llama_cpp._internals import LlamaTokenDataArray
        from llama_cpp.llama_chat_format import Jinja2ChatFormatter

        self.llm = llm
        self.lib = llama_cpp
        self.vocab = llama_cpp.llama_model_get_vocab(llm._model.model)
        self.n_vocab = llm.n_vocab()
        self.full = LlamaTokenDataArray(n_vocab=self.n_vocab)
        self.one_data = (llama_cpp.llama_token_data * 1)()
        self.one = llama_cpp.llama_token_data_array(data=self.one_data, size=1, selected=-1, sorted=False)
        eos, bos = llm.token_eos(), llm.token_bos()
        self.formatter = Jinja2ChatFormatter(
            template=llm.metadata["tokenizer.chat_template"],
            eos_token=llm._model.token_get_text(eos) if eos >= 0 else "",
            bos_token=llm._model.token_get_text(bos) if bos >= 0 else "",
        )

    def tokens(self, messages: list[dict]) -> list[int]:
        text = self.formatter(messages=messages).prompt
        return self.llm.tokenize(text.encode("utf-8"), add_bos=False, special=True)

    def _logits(self):
        import numpy as np

        ptr = self.lib.llama_get_logits_ith(self.llm._ctx.ctx, -1)
        return np.ctypeslib.as_array(ptr, shape=(self.n_vocab,))

    def _pick(self, grammar, logits) -> int:
        import numpy as np

        token = int(np.argmax(logits))
        self.one_data[0].id = token
        self.one_data[0].logit = float(logits[token])
        self.one.size, self.one.selected, self.one.sorted = 1, -1, False
        self.lib.llama_sampler_apply(grammar, ctypes.byref(self.one))
        if math.isfinite(self.one_data[0].logit):
            return token
        self.full.copy_logits(logits)
        self.lib.llama_sampler_apply(grammar, ctypes.byref(self.full.candidates))
        size = int(self.full.candidates.size)
        data = self.full.candidates_data
        best = int(np.argmax(data.logit[:size]))
        return int(data.id[best])

    def generate(self, messages: list[dict], schema: dict, max_tokens: int) -> dict[str, Any]:
        from llama_cpp.llama_grammar import LlamaGrammar

        llm = self.llm
        prompt = self.tokens(messages)
        if len(prompt) + max_tokens > llm.n_ctx():
            raise ValueError(f"Requested tokens ({len(prompt)} + {max_tokens}) exceed context window of {llm.n_ctx()}")
        keep, limit = 0, min(llm.n_tokens, len(prompt) - 1)
        while keep < limit and int(llm.input_ids[keep]) == prompt[keep]:
            keep += 1
        llm.n_tokens = keep
        llm.eval(prompt[keep:])
        rules = LlamaGrammar.from_json_schema(json.dumps(schema), verbose=False)._grammar
        grammar = self.lib.llama_sampler_init_grammar(self.vocab, rules.encode("utf-8"), b"root")
        out: list[int] = []
        finish = "length"
        try:
            for _ in range(max_tokens):
                token = self._pick(grammar, self._logits())
                if self.lib.llama_vocab_is_eog(self.vocab, token):
                    finish = "stop"
                    break
                self.lib.llama_sampler_accept(grammar, token)
                out.append(token)
                llm.eval([token])
        finally:
            self.lib.llama_sampler_free(grammar)
        return {"text": llm.detokenize(out).decode("utf-8", errors="replace"), "finish": finish,
                "promptTokens": len(prompt), "completionTokens": len(out), "reusedTokens": keep}


def answer(generator: JsonGenerator, request: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    out = generator.generate(request["messages"], request["schema"], int(request.get("maxTokens", 1200)))
    return {**out, "seconds": round(time.monotonic() - started, 3)}


def main() -> int:
    if len(sys.argv) != 5:
        print("usage: llm model.gguf n_ctx gpu_layers seed", file=sys.stderr)
        return 2
    path, n_ctx, gpu_layers, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    out = _protocol_stream()
    started = time.monotonic()
    try:
        llm = load(path, n_ctx, gpu_layers, seed)
        generator = JsonGenerator(llm)
    except Exception as exc:  # noqa: BLE001  # the parent tries a smaller context
        _send(out, {"ready": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1
    import llama_cpp

    _send(out, {"ready": True, "nCtx": n_ctx, "gpuLayers": gpu_layers,
                "gpuOffload": bool(llama_cpp.llama_supports_gpu_offload()),
                "seconds": round(time.monotonic() - started, 3)})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        try:
            _send(out, {"id": request.get("id"), **answer(generator, request)})
        except Exception as exc:  # noqa: BLE001  # one bad request should not end the match
            _send(out, {"id": request.get("id"), "error": f"{type(exc).__name__}: {exc}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
