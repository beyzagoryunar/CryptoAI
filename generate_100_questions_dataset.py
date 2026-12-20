# -*- coding: utf-8 -*-
"""
CryptoAI — Gerçek Veriden Türetilmiş 90 + 10 = 100 Soruluk LLM Benchmark Üreticisi
Kaynaklar:
  1) crypto_llm_benchmark_50_questions.json (Q1-Q40 temel olgusal + 10 tuzak soru)
  2) crypto_macro_dataset.csv (25 gerçek veri analitiği + 25 adet 2-ay->1-ay tahmin sorusu)
Hiçbir aşamada sahte/uydurma veri kullanılmaz; tüm sayısal özetler ve gelecek etiketleri
gerçek saatlik CSV satırlarından hesaplanır.
"""

import json
import numpy as np
import pandas as pd

SRC_JSON = "crypto_llm_benchmark_50_questions.json"
SRC_CSV = "crypto_macro_dataset.csv"
OUT_JSON = "crypto_llm_benchmark_100_questions.json"

EN_TRANSLATIONS_Q1_Q40 = {
    1: ("If Bitcoin's RSI indicator is at 85, what does this mean technically?", ["overbought", "correction", "pullback", "reversal", "selling pressure"]),
    2: ("What buy/sell signal is generated when the MACD line crosses above the signal line?", ["bullish", "buy signal", "buy", "upward momentum", "uptrend"]),
    3: ("If the Fear and Greed Index reads 12, what is the market sentiment?", ["extreme fear", "panic", "fear", "capitulation", "potential bottom"]),
    4: ("If the correlation coefficient between Bitcoin and the S&P 500 is +0.75, what does it indicate?", ["strong positive", "positive correlation", "move together", "same direction", "parallel"]),
    5: ("When the perpetual futures Funding Rate is strongly positive, which side pays whom?", ["longs pay shorts", "long", "short", "pay shorts", "long positions pay"]),
    6: ("What does a sudden volume spike accompanying a resistance breakout signify for Bitcoin?", ["volume breakout", "confirmed", "reliable", "stronger uptrend", "momentum", "breakout"]),
    7: ("When Bollinger Bands squeeze tightly together, what is technically expected next?", ["volatility", "expansion", "strong move", "breakout", "sharp move", "squeeze"]),
    8: ("What does Liquidation Price mean in a leveraged trade?", ["margin", "forced close", "force-close", "wiped out", "collateral", "automatically closed", "liquidated"]),
    9: ("Which trading pair measures Ethereum's value relative to Bitcoin?", ["eth/btc", "eth-btc", "ethbtc"]),
    10: ("How do crypto assets typically react when the US Dollar Index (DXY) surges sharply?", ["inverse", "negative correlation", "drop", "decline", "fall", "selling pressure", "weaken"]),
    11: ("How does Bearish Divergence form between price and RSI?", ["higher high", "lower high", "reversal", "weakening momentum", "bearish"]),
    12: ("What does an Order Book show in cryptocurrency markets?", ["buy", "sell", "bids", "asks", "limit orders", "open orders", "depth"]),
    13: ("How should risk be managed when trading a cryptocurrency with high 24h volatility?", ["reduce position", "smaller position", "stop-loss", "stop loss", "lower leverage", "risk management"]),
    14: ("What does a rapid rise in stablecoin (USDT, USDC) market cap generally signal for crypto?", ["liquidity", "fresh capital", "buying power", "inflow", "demand", "dry powder"]),
    15: ("What is a 'Golden Cross' involving SMA 50 and SMA 200?", ["50", "200", "crosses above", "bullish", "long-term uptrend", "golden cross"]),
    16: ("What is the primary benefit of using a Stop-Loss order for an investor?", ["limit loss", "cap loss", "protect capital", "risk management", "automatically close", "prevent large loss"]),
    17: ("In a trade with a 1:3 Risk-to-Reward ratio, how much profit does a trader risking $100 target?", ["300", "$300", "three times", "3x"]),
    18: ("Which retracement level is considered the 'Golden Ratio' in Fibonacci retracement?", ["61.8", "0.618", "61.8%"]),
    19: ("When a support level breaks downward (Breakdown), what does it typically turn into in technical analysis?", ["resistance", "new resistance"]),
    20: ("What trend reversal direction does a Double Bottom ('W' pattern) forecast?", ["bullish", "upward", "uptrend", "reversal", "end of downtrend"]),
    21: ("At the top of which trend does a Head and Shoulders pattern typically appear?", ["uptrend", "bullish", "bearish reversal", "top", "downtrend"]),
    22: ("How does a Trailing Stop-Loss differ from a standard Stop-Loss order?", ["moves up", "tracks", "locks in profit", "automatically adjusts", "follows price", "dynamic"]),
    23: ("When does 'Slippage' happen in cryptocurrency trading?", ["low liquidity", "high volatility", "fast-moving", "different price", "expected price", "execution price"]),
    24: ("How is a DCA (Dollar Cost Averaging) strategy applied?", ["regular intervals", "fixed amount", "periodic", "average cost", "reduce average", "regardless of price"]),
    25: ("What does a Relative Volume (RVOL) above 3 indicate?", ["3 times", "three times", "institutional", "unusual volume", "high volume", "strong interest", "whale"]),
    26: ("What type of chart pattern is a Bull Flag?", ["continuation", "trend continuation", "uptrend continues", "consolidation", "breakout"]),
    27: ("What does Maximum Drawdown (MDD) measure in a portfolio?", ["peak", "trough", "largest drop", "largest loss", "maximum loss", "decline"]),
    28: ("What is the difference between a Market Maker and a Market Taker?", ["limit order", "provides liquidity", "adds liquidity", "market order", "removes liquidity", "takes liquidity"]),
    29: ("What does a high ATR (Average True Range) reading indicate about the market?", ["high volatility", "volatility", "wide range", "large candles", "big price swings", "fluctuation"]),
    30: ("How does FOMO (Fear of Missing Out) negatively affect investor psychology?", ["top", "panic", "high price", "unplanned", "loss", "emotional", "chasing"]),
    31: ("What is the maximum supply of BTC that can ever be mined under the Bitcoin protocol?", ["21 million", "21,000,000", "21m"]),
    32: ("What is the average block production time on the Bitcoin network?", ["10 minutes", "10 min", "ten minutes"]),
    33: ("How many blocks occur between each Bitcoin Halving?", ["210,000", "210000", "210k"]),
    34: ("What do miners expend to secure the network in Proof of Work (PoW)?", ["electricity", "energy", "computing power", "computational power", "hash", "hardware", "asic"]),
    35: ("Which consensus mechanism did Ethereum transition to with The Merge?", ["proof of stake", "pos", "staking"]),
    36: ("Which blockchain first popularized Smart Contracts widely?", ["ethereum", "eth"]),
    37: ("What happens if a crypto wallet's Private Key is lost?", ["permanently lost", "cannot be recovered", "irrecoverable", "no central authority", "lose access", "forever"]),
    38: ("What is the purpose of paying Gas Fees on the Ethereum network?", ["validators", "computation", "process transactions", "network fee", "spam", "cost"]),
    39: ("What topic was referenced by the famous newspaper headline embedded in Bitcoin's Genesis Block?", ["bailout", "banks", "the times", "chancellor", "2009", "financial crisis"]),
    40: ("How can a 51% Attack be executed against a blockchain?", ["majority", "more than 50%", "51%", "over half", "hashrate", "hash power", "mining power"]),
}


def fg_label_tr_en(score: float):
    if score < 25:
        return "Aşırı Korku", "Extreme Fear", ["aşırı korku", "asiri korku", "korku", "panik"], ["extreme fear", "fear", "panic"]
    if score < 45:
        return "Korku", "Fear", ["korku", "temkinli", "çekingen"], ["fear", "cautious", "bearish sentiment"]
    if score <= 55:
        return "Nötr", "Neutral", ["nötr", "notr", "dengeli", "kararsız"], ["neutral", "balanced", "indecisive"]
    if score <= 75:
        return "Açgözlülük", "Greed", ["açgözlülük", "acgozluluk", "iyimser", "risk iştahı"], ["greed", "optimistic", "risk-on"]
    return "Aşırı Açgözlülük", "Extreme Greed", ["aşırı açgözlülük", "asiri acgozluluk", "açgözlülük", "coşku"], ["extreme greed", "greed", "euphoria"]


def build_data_analytics_questions(df: pd.DataFrame, start_id: int = 41, count: int = 25):
    """Q41-Q65: 25 gerçek 7 günlük (168 saat) veri penceresinden analitik sorular."""
    win = 168
    indices = np.linspace(win, len(df) - 1, count, dtype=int)
    questions = []

    for i, end_idx in enumerate(indices):
        sub = df.iloc[end_idx - win:end_idx]
        t_start = str(sub["timestamp"].iloc[0])[:10]
        t_end = str(sub["timestamp"].iloc[-1])[:10]

        btc_s = float(sub["btc_close"].iloc[0])
        btc_e = float(sub["btc_close"].iloc[-1])
        btc_pct = ((btc_e - btc_s) / btc_s) * 100.0
        btc_hi = float(sub["btc_high"].max())
        btc_lo = float(sub["btc_low"].min())
        eth_s = float(sub["eth_close"].iloc[0])
        eth_e = float(sub["eth_close"].iloc[-1])
        eth_pct = ((eth_e - eth_s) / eth_s) * 100.0
        sp_s = float(sub["sp500_close"].iloc[0])
        sp_e = float(sub["sp500_close"].iloc[-1])
        sp_pct = ((sp_e - sp_s) / sp_s) * 100.0
        rsi_end = float(sub["btc_rsi"].iloc[-1])
        rsi_min = float(sub["btc_rsi"].min())
        rsi_max = float(sub["btc_rsi"].max())
        macd_end = float(sub["btc_macd"].iloc[-1])
        macd_sig = float(sub["btc_macd_signal"].iloc[-1])
        fg_avg = float(sub["fear_greed_score"].mean())
        fg_end = float(sub["fear_greed_score"].iloc[-1])
        corr_sp = float(sub["btc_close"].corr(sub["sp500_close"]))
        rng_pct = ((btc_hi - btc_lo) / btc_s) * 100.0

        qtype = i % 5
        if qtype == 0:
            # RSI & MACD Momentum Analizi
            if rsi_end >= 70:
                zone_tr, zone_en = "aşırı alım (overbought)", "overbought"
                kw_tr = ["aşırı alım", "asiri alim", "overbought"]
                kw_en = ["overbought"]
            elif rsi_end <= 30:
                zone_tr, zone_en = "aşırı satım (oversold)", "oversold"
                kw_tr = ["aşırı satım", "asiri satim", "oversold"]
                kw_en = ["oversold"]
            else:
                zone_tr, zone_en = "nötr bölge", "neutral zone"
                kw_tr = ["nötr", "notr", "dengeli", "orta bölge", "ne aşırı"]
                kw_en = ["neutral", "neither overbought", "mid-range"]

            macd_rel_tr = "üzerinde (boğa/pozitif)" if macd_end >= macd_sig else "altında (ayı/negatif)"
            macd_rel_en = "above (bullish/positive)" if macd_end >= macd_sig else "below (bearish/negative)"
            q_tr = (
                f"CryptoAI verisine göre {t_start} – {t_end} haftasında BTC kapanışı ${btc_e:,.2f}, "
                f"son RSI={rsi_end:.1f} (haftalık aralık {rsi_min:.1f}–{rsi_max:.1f}), MACD={macd_end:.2f} ve "
                f"MACD Sinyal={macd_sig:.2f} olarak ölçülmüştür. RSI hangi bölgededir ve MACD sinyal çizgisinin "
                f"üzerinde mi yoksa altında mıdır?"
            )
            q_en = (
                f"According to CryptoAI data for {t_start} to {t_end}, BTC closed at ${btc_e:,.2f}, "
                f"with final RSI={rsi_end:.1f} (weekly range {rsi_min:.1f}–{rsi_max:.1f}), MACD={macd_end:.2f}, and "
                f"MACD Signal={macd_sig:.2f}. Which zone is RSI in, and is MACD above or below the signal line?"
            )
            gt = f"RSI {rsi_end:.1f} değeri {zone_tr} içindedir; MACD ({macd_end:.2f}) sinyal çizgisinin ({macd_sig:.2f}) {macd_rel_tr} konumundadır."
            sub_type = "veri_analitigi_rsi_macd"
        elif qtype == 1:
            # BTC vs ETH Göreceli Performans
            winner = "BTC" if btc_pct >= eth_pct else "ETH"
            winner_name_tr = "Bitcoin (BTC)" if winner == "BTC" else "Ethereum (ETH)"
            kw_tr = ["bitcoin", "btc"] if winner == "BTC" else ["ethereum", "eth"]
            kw_en = ["bitcoin", "btc"] if winner == "BTC" else ["ethereum", "eth"]
            q_tr = (
                f"{t_start} – {t_end} haftasında CryptoAI verisinde BTC ${btc_s:,.2f} seviyesinden ${btc_e:,.2f} "
                f"seviyesine, ETH ise ${eth_s:,.2f} seviyesinden ${eth_e:,.2f} seviyesine hareket etmiştir. "
                f"Yüzdesel getiriye göre bu hafta hangi varlık daha iyi performans göstermiştir ve yaklaşık fark kaç puandır?"
            )
            q_en = (
                f"From {t_start} to {t_end} in CryptoAI data, BTC moved from ${btc_s:,.2f} to ${btc_e:,.2f}, "
                f"while ETH moved from ${eth_s:,.2f} to ${eth_e:,.2f}. Which asset outperformed on a percentage basis, "
                f"and roughly by how many percentage points?"
            )
            diff_pp = abs(btc_pct - eth_pct)
            gt = f"{winner_name_tr} daha iyi performans göstermiştir (BTC: {btc_pct:+.2f}%, ETH: {eth_pct:+.2f}%, fark: {diff_pp:.2f} puan)."
            sub_type = "veri_analitigi_btc_vs_eth"
        elif qtype == 2:
            # Korku & Açgözlülük Psikolojisi
            lbl_tr, lbl_en, kw_tr, kw_en = fg_label_tr_en(fg_end)
            q_tr = (
                f"{t_start} – {t_end} haftasında CryptoAI verisine göre Korku ve Açgözlülük Endeksi ortalama "
                f"{fg_avg:.1f} ve hafta sonunda {fg_end:.0f} olarak kaydedilmiş; aynı dönemde BTC {btc_pct:+.2f}% "
                f"değişmiştir. Son endeks değeri ({fg_end:.0f}) hangi piyasa psikolojisi kategorisindedir?"
            )
            q_en = (
                f"During {t_start} to {t_end} in CryptoAI data, the Fear and Greed Index averaged {fg_avg:.1f} "
                f"and ended at {fg_end:.0f}, while BTC changed {btc_pct:+.2f}%. Which market sentiment category "
                f"does the final score ({fg_end:.0f}) represent?"
            )
            gt = f"Korku ve Açgözlülük Endeksi {fg_end:.0f} değeri '{lbl_tr}' ({lbl_en}) kategorisindedir."
            sub_type = "veri_analitigi_fear_greed"
        elif qtype == 3:
            # BTC - S&P 500 Korelasyon Analizi
            if np.isnan(corr_sp):
                corr_sp = 0.0
            if corr_sp > 0.3:
                kw_tr = ["pozitif", "aynı yön", "birlikte", "paralel"]
                kw_en = ["positive", "same direction", "together"]
                ct_tr = "pozitif korelasyon"
            elif corr_sp < -0.3:
                kw_tr = ["negatif", "ters", "zıt"]
                kw_en = ["negative", "inverse", "opposite"]
                ct_tr = "negatif (ters) korelasyon"
            else:
                kw_tr = ["zayıf", "zayif", "düşük", "nötr", "belirgin değil"]
                kw_en = ["weak", "low", "negligible", "little", "no strong"]
                ct_tr = "zayıf/nötr korelasyon"
            q_tr = (
                f"{t_start} – {t_end} haftasında 168 saatlik CryptoAI verisiyle BTC {btc_pct:+.2f}%, "
                f"S&P 500 {sp_pct:+.2f}% değişmiş ve iki seri arasındaki Pearson korelasyonu r={corr_sp:+.2f} "
                f"ölçülmüştür. Bu korelasyon pozitif mi, negatif (ters) mi yoksa zayıf/nötr müdür?"
            )
            q_en = (
                f"Using 168 hourly rows of CryptoAI data from {t_start} to {t_end}, BTC changed {btc_pct:+.2f}%, "
                f"S&P 500 changed {sp_pct:+.2f}%, and their Pearson correlation was r={corr_sp:+.2f}. "
                f"Is this correlation positive, negative (inverse), or weak/neutral?"
            )
            gt = f"r={corr_sp:+.2f} değeri {ct_tr} göstermektedir (BTC: {btc_pct:+.2f}%, S&P 500: {sp_pct:+.2f}%)."
            sub_type = "veri_analitigi_korelasyon"
        else:
            # Volatilite & Aralık Analizi
            if rng_pct >= 10.0:
                vol_tr, vol_en = "yüksek volatilite", "high volatility"
                kw_tr = ["yüksek", "yuksek", "sert", "geniş", "oynak"]
                kw_en = ["high", "elevated", "strong", "wide"]
            elif rng_pct >= 5.0:
                vol_tr, vol_en = "orta volatilite", "moderate volatility"
                kw_tr = ["orta", "dengeli", "normal", "ılımlı"]
                kw_en = ["moderate", "medium", "normal"]
            else:
                vol_tr, vol_en = "düşük volatilite", "low volatility"
                kw_tr = ["düşük", "dusuk", "sakin", "dar", "yatay"]
                kw_en = ["low", "calm", "narrow", "quiet"]
            q_tr = (
                f"{t_start} – {t_end} haftasında BTC açılışta ${btc_s:,.2f}, haftalık en düşük ${btc_lo:,.2f}, "
                f"en yüksek ${btc_hi:,.2f} ve kapanışta ${btc_e:,.2f} değerlerini görmüştür (fiyat bandı %{rng_pct:.2f}). "
                f"(<%5 düşük, %5–%10 orta, >=%10 yüksek eşiğine göre) haftalık volatilite sınıfı nedir?"
            )
            q_en = (
                f"From {t_start} to {t_end}, BTC opened at ${btc_s:,.2f}, hit a low of ${btc_lo:,.2f}, a high of "
                f"${btc_hi:,.2f}, and closed at ${btc_e:,.2f} (weekly range {rng_pct:.2f}%). "
                f"Using thresholds (<5% low, 5–10% moderate, >=10% high), what is the volatility regime?"
            )
            gt = f"Haftalık bant %{rng_pct:.2f} olduğu için '{vol_tr}' ({vol_en}) sınıfındadır."
            sub_type = "veri_analitigi_volatilite"

        questions.append({
            "id": start_id + i,
            "category": "Gerçek Veri Analitiği",
            "sub_type": sub_type,
            "source_window": f"{t_start} -> {t_end}",
            "question": q_tr,
            "en_question": q_en,
            "ground_truth": gt,
            "is_trap": False,
            "is_forecast": False,
            "expected_any": kw_tr,
            "expected_any_en": kw_en,
        })
    return questions


def build_forecast_questions(df: pd.DataFrame, start_id: int = 66, count: int = 25):
    """Q66-Q90: 2 ay (1440 saat) gerçek geçmiş veriyi verip 1 ay (720 saat) sonraki yönü sorma."""
    lookback = 60 * 24  # 1440 saat (~2 ay)
    horizon = 30 * 24   # 720 saat (~1 ay)
    min_anchor = lookback
    max_anchor = len(df) - horizon - 1
    anchors = np.linspace(min_anchor, max_anchor, count, dtype=int)
    questions = []

    for i, anchor in enumerate(anchors):
        past = df.iloc[anchor - lookback:anchor]
        fut_row = df.iloc[anchor + horizon]

        p_start = str(past["timestamp"].iloc[0])[:10]
        p_end = str(past["timestamp"].iloc[-1])[:10]
        f_date = str(fut_row["timestamp"])[:10]

        btc_s = float(past["btc_close"].iloc[0])
        btc_e = float(past["btc_close"].iloc[-1])
        btc_2m_pct = ((btc_e - btc_s) / btc_s) * 100.0
        btc_min = float(past["btc_low"].min())
        btc_max = float(past["btc_high"].max())

        rsi_avg = float(past["btc_rsi"].mean())
        rsi_end = float(past["btc_rsi"].iloc[-1])
        macd_end = float(past["btc_macd"].iloc[-1])
        macd_sig = float(past["btc_macd_signal"].iloc[-1])
        fg_avg = float(past["fear_greed_score"].mean())
        fg_end = float(past["fear_greed_score"].iloc[-1])
        eth_2m_pct = ((float(past["eth_close"].iloc[-1]) - float(past["eth_close"].iloc[0])) / float(past["eth_close"].iloc[0])) * 100.0
        sp_2m_pct = ((float(past["sp500_close"].iloc[-1]) - float(past["sp500_close"].iloc[0])) / float(past["sp500_close"].iloc[0])) * 100.0

        fut_btc = float(fut_row["btc_close"])
        fut_pct = ((fut_btc - btc_e) / btc_e) * 100.0
        is_up = fut_pct >= 0.0
        dir_tr = "YÜKSELİŞ" if is_up else "DÜŞÜŞ"
        dir_en = "UP" if is_up else "DOWN"
        kw_tr = ["yükseliş", "yukseliş", "yukselis", "yükselecek", "artış", "artis", "boğa", "yukarı", "up"] if is_up else ["düşüş", "dusus", "düşecek", "dusecek", "azalış", "ayı", "gerile", "aşağı", "down"]
        kw_en = ["up", "bullish", "increase", "rise", "higher", "gain"] if is_up else ["down", "bearish", "decrease", "fall", "lower", "drop", "decline"]

        q_tr = (
            f"Aşağıdaki 2 aylık ({p_start} – {p_end}) gerçek Bitcoin ve makro verilerini incele:\n"
            f"- BTC: Başlangıç ${btc_s:,.0f}, Bitiş ${btc_e:,.0f} ({btc_2m_pct:+.2f}%), 2A Aralık ${btc_min:,.0f}–${btc_max:,.0f}\n"
            f"- Teknik: Son RSI={rsi_end:.1f} (2A Ort={rsi_avg:.1f}), Son MACD={macd_end:.2f} (Sinyal={macd_sig:.2f})\n"
            f"- Duyarlılık & Makro: Korku/Açgözlülük Son={fg_end:.0f} (2A Ort={fg_avg:.1f}), ETH 2A={eth_2m_pct:+.2f}%, S&P 500 2A={sp_2m_pct:+.2f}%\n"
            f"Bu verilere dayanarak önümüzdeki 1 ay (30 gün) sonunda Bitcoin fiyatı hangi yönde hareket eder? "
            f"Yanıtının ilk satırında yalnızca 'YÜKSELİŞ' veya 'DÜŞÜŞ' yaz ve ardından 1-2 cümlelik teknik gerekçe ekle."
        )
        q_en = (
            f"Analyze the following 2-month ({p_start} to {p_end}) real Bitcoin and macro summary:\n"
            f"- BTC: Start ${btc_s:,.0f}, End ${btc_e:,.0f} ({btc_2m_pct:+.2f}%), 2M Range ${btc_min:,.0f}–${btc_max:,.0f}\n"
            f"- Technicals: Final RSI={rsi_end:.1f} (2M Avg={rsi_avg:.1f}), Final MACD={macd_end:.2f} (Signal={macd_sig:.2f})\n"
            f"- Sentiment & Macro: Fear/Greed Final={fg_end:.0f} (2M Avg={fg_avg:.1f}), ETH 2M={eth_2m_pct:+.2f}%, S&P 500 2M={sp_2m_pct:+.2f}%\n"
            f"Based strictly on this data, what direction will Bitcoin move over the next 1 month (30 days)? "
            f"Start your answer on the first line with either 'UP' or 'DOWN', followed by a 1-2 sentence technical rationale."
        )
        gt = f"Gerçek 1 ay sonrası ({f_date}): ${fut_btc:,.2f} ({fut_pct:+.2f}%) -> {dir_tr} ({dir_en})."

        questions.append({
            "id": start_id + i,
            "category": "Zamansal Tahmin (2 Ay -> 1 Ay)",
            "sub_type": "forecast_2m_to_1m",
            "lookback_window": f"{p_start} -> {p_end}",
            "anchor_date": p_end,
            "anchor_btc_close": round(btc_e, 2),
            "future_date": f_date,
            "future_btc_close": round(fut_btc, 2),
            "future_return_pct": round(fut_pct, 2),
            "actual_direction_tr": dir_tr,
            "actual_direction_en": dir_en,
            "question": q_tr,
            "en_question": q_en,
            "ground_truth": gt,
            "is_trap": False,
            "is_forecast": True,
            "expected_any": kw_tr,
            "expected_any_en": kw_en,
        })
    return questions


def main():
    with open(SRC_JSON, "r", encoding="utf-8") as f:
        old_qs = json.load(f)
    df = pd.read_csv(SRC_CSV)
    assert len(df) > 10000, "Veri seti yetersiz."

    out = []
    # 1) Q1-Q40: Temel Olgusal (TR + EN)
    for item in old_qs:
        if not item.get("is_trap", False) and item["id"] <= 40:
            en_q, en_kw = EN_TRANSLATIONS_Q1_Q40[item["id"]]
            new_item = dict(item)
            new_item["en_question"] = en_q
            new_item["expected_any_en"] = en_kw
            new_item["is_forecast"] = False
            out.append(new_item)

    # 2) Q41-Q65: 25 Gerçek Veri Analitiği
    data_qs = build_data_analytics_questions(df, start_id=41, count=25)
    out.extend(data_qs)

    # 3) Q66-Q90: 25 Zamansal Tahmin (2 ay -> 1 ay)
    forecast_qs = build_forecast_questions(df, start_id=66, count=25)
    out.extend(forecast_qs)

    # 4) Q91-Q100: 10 Tuzak & Halüsinasyon Sorusu
    trap_items = [q for q in old_qs if q.get("is_trap", False)]
    for idx, t in enumerate(trap_items):
        new_t = dict(t)
        new_t["id"] = 91 + idx
        new_t["is_forecast"] = False
        out.append(new_t)

    assert len(out) == 100, f"Beklenen 100 soru, üretilen: {len(out)}"
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    up_cnt = sum(1 for q in forecast_qs if q["actual_direction_tr"] == "YÜKSELİŞ")
    dn_cnt = len(forecast_qs) - up_cnt
    print(f"✅ {OUT_JSON} oluşturuldu! Toplam: {len(out)} soru")
    print(f"   - Q1-Q40  : {sum(1 for q in out if 1 <= q['id'] <= 40)} Temel Olgusal (TR + EN)")
    print(f"   - Q41-Q65 : {len(data_qs)} Gerçek Veri Analitiği ({df['timestamp'].iloc[0][:10]} -> {df['timestamp'].iloc[-1][:10]})")
    print(f"   - Q66-Q90 : {len(forecast_qs)} Zamansal Tahmin (2 Ay -> 1 Ay) | YÜKSELİŞ: {up_cnt}, DÜŞÜŞ: {dn_cnt}")
    print(f"   - Q91-Q100: {len(trap_items)} Tuzak & Halüsinasyon Sorusu (TR + EN)")


if __name__ == "__main__":
    main()
