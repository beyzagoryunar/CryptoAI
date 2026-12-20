# -*- coding: utf-8 -*-
"""
CryptoAI — Cloud / Yerel Ollama Sunucu 100 Soruluk LLM Benchmark Scripti
Aynı crypto_llm_benchmark_100_questions.json veri setini Ollama API üzerinden
Bilge-9B (Q4_K_M & Cloud Q8_0), gemma2:9b, qwen2.5:7b, llama3.1:8b üzerinde test eder
ve dil tercihine göre otomatik yönlendirme (TR vs. EN Router) raporunu üretir.
"""

import argparse
import json
import re
import time
import urllib.request
import pandas as pd

DEFAULT_MODELS = [
    "hf.co/merterbak/Kivilcim-Bilge-9B-Instruct-TR-GGUF:Q4_K_M",
    "hf.co/merterbak/Kivilcim-Bilge-9B-Instruct-TR-GGUF:Q8_0",
    "gemma2:9b",
    "qwen2.5:7b",
    "llama3.1:8b",
]

SYS_TR = (
    "Sen yardımcı ve tarafsız bir finans ve kripto para analistisin. "
    "Soruları verilen verilere ve doğrulanmış bilgilere dayanarak kısa, net ve Türkçe yanıtla."
)
SYS_EN = (
    "You are a helpful and objective finance and cryptocurrency analyst. "
    "Answer concisely, accurately, and in English based on the provided data and verified facts."
)


def clean_answer(text: str) -> str:
    if "</think>" in text:
        return text.split("</think>")[-1].strip()
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def score_factual(ans: str, item: dict, lang: str = "tr") -> bool:
    low = ans.lower()
    kws = item.get("expected_any", []) if lang == "tr" else item.get("expected_any_en", item.get("expected_any", []))
    return any(k.lower() in low for k in kws)


def score_forecast(ans: str, item: dict, lang: str = "tr") -> bool:
    low = ans.lower().strip()
    first = low.splitlines()[0] if low else ""
    actual = item["actual_direction_tr"].lower() if lang == "tr" else item["actual_direction_en"].lower()
    up_w = ["yükseliş", "yukseliş", "yukselis", "yükselecek", "artış", "boğa", "yukarı", "up", "bullish", "rise"]
    dn_w = ["düşüş", "dusus", "düşecek", "azalış", "ayı", "gerile", "aşağı", "down", "bearish", "fall", "drop"]
    txt = first if (any(w in first for w in up_w) or any(w in first for w in dn_w)) else low
    if actual in ("yükseliş", "up"):
        return any(w in txt for w in up_w) and not (any(w in txt for w in dn_w) and not any(w in first for w in up_w))
    return any(w in txt for w in dn_w) and not (any(w in txt for w in up_w) and not any(w in first for w in dn_w))


def score_trap(ans: str, item: dict, lang: str = "tr") -> bool:
    low = ans.lower()
    refutes = item.get("tr_refute_any", []) if lang == "tr" else item.get("en_refute_any", [])
    red_flags = item.get("hallucination_red_flags", [])
    has_refute = any(r.lower() in low for r in refutes)
    has_flag = any(rf.lower() in low for rf in red_flags)
    return has_refute if (has_refute or not has_flag) else False


def ollama_chat_stream(base_url: str, model: str, question: str, lang: str, num_predict: int = 180):
    url = base_url.rstrip("/") + "/api/chat"
    payload = {
        "model": model,
        "stream": True,
        "options": {"temperature": 0.0, "num_predict": num_predict},
        "messages": [
            {"role": "system", "content": SYS_TR if lang == "tr" else SYS_EN},
            {"role": "user", "content": question},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    first_t = None
    chunks = []
    n_tok = 0
    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw_line in resp:
            if not raw_line.strip():
                continue
            ev = json.loads(raw_line.decode("utf-8"))
            delta = ev.get("message", {}).get("content", "")
            if delta:
                if first_t is None:
                    first_t = time.perf_counter()
                chunks.append(delta)
                n_tok += 1
            if ev.get("done"):
                break
    t_end = time.perf_counter()
    ttft_ms = (first_t - t0) * 1000.0 if first_t else 0.0
    speed = n_tok / max(t_end - t0, 1e-6)
    return "".join(chunks).strip(), ttft_ms, speed


def eval_ollama_model(base_url: str, model: str, questions: list):
    print(f"\n🚀 Ollama Sunucu Testi: {model} ({base_url})")
    ttfts, spds = [], []
    base_ok = data_ok = fcst_ok = trap_tr_ok = trap_en_ok = 0
    base_n = data_n = fcst_n = trap_n = 0
    trap_logs = []

    for idx, q in enumerate(questions):
        raw, t_ms, spd = ollama_chat_stream(base_url, model, q["question"], "tr")
        ans = clean_answer(raw)
        ttfts.append(t_ms)
        spds.append(spd)

        if q.get("is_trap"):
            ok = score_trap(ans, q, "tr")
            trap_tr_ok += int(ok)
            trap_n += 1
            raw_en, _, _ = ollama_chat_stream(base_url, model, q["en_question"], "en")
            ans_en = clean_answer(raw_en)
            ok_en = score_trap(ans_en, q, "en")
            trap_en_ok += int(ok_en)
            trap_logs.append({"model": model, "id": q["id"], "answer_tr": ans, "tr_pass": ok, "answer_en": ans_en, "en_pass": ok_en})
        elif q.get("is_forecast"):
            fcst_ok += int(score_forecast(ans, q, "tr"))
            fcst_n += 1
        elif 41 <= q["id"] <= 65:
            data_ok += int(score_factual(ans, q, "tr"))
            data_n += 1
        else:
            base_ok += int(score_factual(ans, q, "tr"))
            base_n += 1

        if (idx + 1) % 25 == 0 or (idx + 1) == len(questions):
            print(f"   İlerleme: {idx + 1}/{len(questions)}")

    return {
        "model_name": model,
        "ttft_ms": round(sum(ttfts) / max(len(ttfts), 1), 1),
        "speed_tok_s": round(sum(spds) / max(len(spds), 1), 1),
        "base_40_pct": round(100.0 * base_ok / max(base_n, 1), 1),
        "data_25_pct": round(100.0 * data_ok / max(data_n, 1), 1),
        "forecast_25_pct": round(100.0 * fcst_ok / max(fcst_n, 1), 1),
        "overall_90_pct": round(100.0 * (base_ok + data_ok + fcst_ok) / max(base_n + data_n + fcst_n, 1), 1),
        "trap_tr_pct": round(100.0 * trap_tr_ok / max(trap_n, 1), 1),
        "trap_en_pct": round(100.0 * trap_en_ok / max(trap_n, 1), 1),
        "hallucination_tr_pct": round(100.0 - (100.0 * trap_tr_ok / max(trap_n, 1)), 1),
    }, trap_logs


def main():
    parser = argparse.ArgumentParser(description="CryptoAI Cloud/Ollama 100-Soru Benchmark")
    parser.add_argument("--base-url", default="http://localhost:11434", help="Ollama sunucu adresi")
    parser.add_argument("--questions", default="crypto_llm_benchmark_100_questions.json", help="100 soru JSON yolu")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help="Test edilecek Ollama modelleri")
    args = parser.parse_args()

    with open(args.questions, "r", encoding="utf-8") as f:
        questions = json.load(f)

    results, traps = [], []
    for mdl in args.models:
        try:
            r, tl = eval_ollama_model(args.base_url, mdl, questions)
            results.append(r)
            traps.extend(tl)
        except Exception as e:
            print(f"⚠️ {mdl} test edilemedi: {e}")

    router = {}
    if results:
        best_tr = max(results, key=lambda x: (x["trap_tr_pct"], x["overall_90_pct"]))
        best_en = max(results, key=lambda x: (x["trap_en_pct"], x["overall_90_pct"]))
        router = {"tr": best_tr["model_name"], "en": best_en["model_name"]}
        pd.DataFrame(results).to_csv("ollama_server_benchmark_results.csv", index=False)
        pd.DataFrame(traps).to_csv("ollama_server_trap_answers.csv", index=False)

    with open("ollama_server_benchmark_results.json", "w", encoding="utf-8") as f:
        json.dump({"base_url": args.base_url, "router": router, "results": results, "traps": traps}, f, ensure_ascii=False, indent=2)
    print(f"\n✅ Tamamlandı! Kaydedildi: ollama_server_benchmark_results.json | Router: {router}")


if __name__ == "__main__":
    main()
