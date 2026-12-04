import sys
import time

import numpy as np

from llm_client import load_settings, resolve_api_key, resolve_model, resolve_stt_model, stream_chat

QUESTION = "Tell me about a time you had a conflict with a teammate and how you resolved it."
CONTEXT = "Candidate: backend engineer, 3 years Python/Go. Role: Senior Backend Engineer at a fintech."
SILENCE_WAIT_MS = 450


def bench_stt(name: str, pref: str) -> int:
    from audio_stt import load_model

    print(f"Loading faster-whisper {name} (device preference: {pref})...")
    model, label, note = load_model(name, pref)
    print(f"Speech device in use: {label}" + (f"  ({note})" if note else ""))
    t = np.arange(3 * 16000) / 16000
    audio = (0.1 * np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 3 * t) > 0)).astype(np.float32)

    def run():
        t0 = time.perf_counter()
        segs, _ = model.transcribe(audio, language="en", beam_size=1, vad_filter=False)
        list(segs)
        return int((time.perf_counter() - t0) * 1000)

    run()  # warm-up
    ms = min(run() for _ in range(3))
    print(f"STT Latency: {ms} ms (3s audio, no VAD, best of 3 after warm-up)")
    return ms


def bench_llm(key: str, model: str):
    print(f"Calling NVIDIA NIM model {model} (streaming)...")
    first = []
    ttft, total, text = stream_chat(
        key, model, CONTEXT, QUESTION,
        on_token=lambda tok: first.append(tok) if len(first) < 1 else None,
    )
    print(f"LLM TTFT: {ttft} ms")
    print(f"LLM Total: {total} ms")
    print("--- answer ---\n" + text + "\n--------------")
    return ttft, total


def main():
    settings = load_settings()
    key = sys.argv[1] if len(sys.argv) > 1 else resolve_api_key(settings)
    model = resolve_model(settings)
    stt_ms = bench_stt(resolve_stt_model(settings), settings.get("device", "auto"))
    if not key:
        print("No API key: pass it as an argument, set NVIDIA_API_KEY, or save it in the app's Settings.")
        sys.exit(2)
    try:
        ttft, _ = bench_llm(key, model)
    except Exception as e:
        print(f"LLM call failed: {e}")
        sys.exit(1)
    print(f"Estimated End-to-End First-Word Latency: {stt_ms + ttft} ms "
          f"(+ ~{SILENCE_WAIT_MS} ms end-of-speech wait in live use)")
    if ttft < 1000:
        print("PASS")
    else:
        print("TTFT >= 1000 ms. Switch NVIDIA_MODEL to meta/llama-3.1-8b-instruct (in .env or app Settings).")


if __name__ == "__main__":
    main()
