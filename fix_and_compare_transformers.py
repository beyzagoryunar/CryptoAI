# -*- coding: utf-8 -*-
"""
CryptoAI: Informer vs. Autoformer 4 Kat Hata Analizi ve 4 Finansal Transformer Düzeltmesi
- Gerçek 18.138+ saatlik crypto_macro_dataset.csv verisi üzerinde çalışır (sahte/mock veri yoktur).
- Eski hatalı Informer (dim_feedforward=2048, Conv1d+BN+ELU eksikliği, ham MaxPool son adım kaybı)
  ile literatüre uygun düzeltilmiş Informer, Autoformer, PatchTST ve Vanilla Transformer'ı kıyaslar.
"""

import os
os.environ['MPLCONFIGDIR'] = os.path.abspath('.mpl_cache')

import json
import math
import time
import warnings
import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

warnings.filterwarnings('ignore')
plt.rcParams['text.parse_math'] = False


class PositionalEncoding(nn.Module):
    def __init__(self, d_model, max_len=24):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        position = torch.arange(0, max_len, dtype=torch.float).unsqueeze(1)
        div_term = torch.exp(torch.arange(0, d_model, 2).float() * (-math.log(10000.0) / d_model))
        pe[:, 0::2] = torch.sin(position * div_term)
        pe[:, 1::2] = torch.cos(position * div_term)
        self.register_buffer('pe', pe.unsqueeze(0))

    def forward(self, x):
        return x + self.pe[:, :x.size(1)]


# 0. ESKİ HATALI INFORMER (Karşılaştırma için önceki Hücre 8 implementasyonunun birebir kopyası)
class InformerOldBuggy(nn.Module):
    def __init__(self, input_dim=7, d_model=64, nhead=4):
        super().__init__()
        self.proj = nn.Linear(input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=24)
        # HATA 1: dim_feedforward belirtilmediği için PyTorch varsayılanı 2048 kullanılır (~280K param / overfitting)
        # HATA 2: Conv1d + BatchNorm1d + ELU damıtma bloğu yok
        self.enc1 = nn.TransformerEncoderLayer(d_model=d_model, nhead=nhead, batch_first=True)
        # HATA 3: Ham MaxPool1d(2, 2) son t adımındaki fiyat sinyalini ezip bozar ve residual bağ yoktur
        self.pool = nn.MaxPool1d(kernel_size=2, stride=2)
        self.enc2 = nn.TransformerEncoderLayer(d_model=d_model, nhead=nhead, batch_first=True)
        self.fc = nn.Linear(d_model, 1)

    def forward(self, x):
        h = self.enc1(self.pe(self.proj(x)))
        h = self.pool(h.transpose(1, 2)).transpose(1, 2)
        h = self.enc2(h)
        return self.fc(h[:, -1, :])


# 1. DÜZELTİLMİŞ VANILLA TRANSFORMER
class VanillaTransformerFixed(nn.Module):
    def __init__(self, input_dim=7, d_model=64, nhead=4, num_layers=2, dim_feedforward=128, dropout=0.1):
        super().__init__()
        self.proj = nn.Linear(input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=24)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=dim_feedforward,
            dropout=dropout, batch_first=True, activation='gelu'
        )
        self.enc = nn.TransformerEncoder(enc_layer, num_layers=num_layers)
        self.fc = nn.Sequential(nn.Linear(d_model, 32), nn.GELU(), nn.Linear(32, 1))

    def forward(self, x):
        h = self.enc(self.pe(self.proj(x)))
        return self.fc(h[:, -1, :])


# 2. DÜZELTİLMİŞ INFORMER (Zhou vd., AAAI 2021 makalesine uygun Conv1d+BN+ELU+MaxPool damıtma & t-ankor füzyonu)
class InformerFixed(nn.Module):
    def __init__(self, input_dim=7, d_model=64, nhead=4, dim_feedforward=128, dropout=0.1):
        super().__init__()
        self.proj = nn.Linear(input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=24)
        self.enc1 = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=dim_feedforward,
            dropout=dropout, batch_first=True, activation='gelu'
        )
        # Makaledeki gerçek Distilling bloğu: Conv1d -> BatchNorm1d -> ELU -> MaxPool1d
        self.distill_conv = nn.Conv1d(d_model, d_model, kernel_size=3, padding=1)
        self.distill_norm = nn.BatchNorm1d(d_model)
        self.distill_act = nn.ELU()
        self.distill_pool = nn.MaxPool1d(kernel_size=3, stride=2, padding=1)
        self.enc2 = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=dim_feedforward,
            dropout=dropout, batch_first=True, activation='gelu'
        )
        # Damıtılmış küresel bağlam + son zaman adımı t çapası (residual anchor fusion)
        self.fc = nn.Sequential(nn.Linear(d_model * 2, 32), nn.GELU(), nn.Linear(32, 1))

    def forward(self, x):
        h1 = self.enc1(self.pe(self.proj(x)))              # [B, 24, D]
        hd = self.distill_conv(h1.transpose(1, 2))           # [B, D, 24]
        hd = self.distill_act(self.distill_norm(hd))
        hd = self.distill_pool(hd).transpose(1, 2)           # [B, 12, D]
        h2 = self.enc2(hd)                                   # [B, 12, D]
        fused = torch.cat([h2[:, -1, :], h1[:, -1, :]], dim=-1)
        return self.fc(fused)


# 3. DÜZELTİLMİŞ AUTOFORMER (Wu vd., NeurIPS 2021 — Seri Ayrıştırma + FFT Spektral/Otokorelasyon + Toplanabilir Trend)
class AutoformerFixed(nn.Module):
    def __init__(self, input_dim=7, seq_len=24, d_model=64, nhead=4, dim_feedforward=128, dropout=0.1):
        super().__init__()
        self.avg_pool = nn.AvgPool1d(kernel_size=5, stride=1, padding=2)
        self.proj_s = nn.Linear(input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=seq_len)
        self.enc_s = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=dim_feedforward,
            dropout=dropout, batch_first=True, activation='gelu'
        )
        # Frekans uzayı periyodik otokorelasyon vurgusu (rFFT)
        self.freq_proj = nn.Linear(d_model, d_model)
        self.seasonal_head = nn.Linear(d_model, 1)
        # İlerleyici trend bileşeni (doğrusal projeksiyon)
        self.trend_head = nn.Sequential(
            nn.Linear(seq_len * input_dim, 64),
            nn.GELU(),
            nn.Linear(64, 1),
        )

    def forward(self, x):
        B = x.size(0)
        trend = self.avg_pool(x.transpose(1, 2)).transpose(1, 2)
        seasonal = x - trend

        s_h = self.pe(self.proj_s(seasonal))
        # Spektral otokorelasyon güçlendirme
        s_fft = torch.fft.rfft(s_h, dim=1)
        power = torch.abs(s_fft)
        s_autocorr = torch.fft.irfft(s_fft * power, n=x.size(1), dim=1)
        s_h = self.enc_s(s_h + 0.1 * self.freq_proj(s_autocorr))
        seasonal_pred = self.seasonal_head(s_h[:, -1, :])

        trend_pred = self.trend_head(trend.reshape(B, -1))
        return trend_pred + seasonal_pred


# 4. DÜZELTİLMİŞ PATCHTST (Nie vd., ICLR 2023)
class PatchTSTFixed(nn.Module):
    def __init__(self, input_dim=7, seq_len=24, patch_len=6, stride=3, d_model=64, nhead=4, num_layers=2, dim_feedforward=128, dropout=0.1):
        super().__init__()
        self.patch_len = patch_len
        self.stride = stride
        self.num_patches = (seq_len - patch_len) // stride + 1
        self.patch_proj = nn.Linear(patch_len * input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=self.num_patches)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=nhead, dim_feedforward=dim_feedforward,
            dropout=dropout, batch_first=True, activation='gelu'
        )
        self.enc = nn.TransformerEncoder(enc_layer, num_layers=num_layers)
        self.fc = nn.Sequential(nn.Linear(d_model * self.num_patches, 32), nn.GELU(), nn.Linear(32, 1))

    def forward(self, x):
        B = x.size(0)
        patches = [x[:, i * self.stride:i * self.stride + self.patch_len, :].reshape(B, -1) for i in range(self.num_patches)]
        h = self.enc(self.pe(self.patch_proj(torch.stack(patches, dim=1))))
        return self.fc(h.reshape(B, -1))


def train_and_eval(model_cls, kwargs, X_train, y_train, X_test, actual_prices, scaler_y, device,
                   epochs=30, lr=1e-3, wd=1e-4, use_scheduler=True, clip_grad=True):
    torch.manual_seed(42)
    np.random.seed(42)

    model = model_cls(**kwargs).to(device)
    param_count = sum(p.numel() for p in model.parameters())

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(X_train), torch.from_numpy(y_train)),
        batch_size=256,
        shuffle=True,
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=wd)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs) if use_scheduler else None
    criterion = nn.MSELoss()

    t0 = time.perf_counter()
    model.train()
    for _ in range(epochs):
        for bx, by in train_loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            loss = criterion(model(bx), by)
            loss.backward()
            if clip_grad:
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        if scheduler is not None:
            scheduler.step()
    dur = time.perf_counter() - t0

    model.eval()
    with torch.no_grad():
        preds_s = model(torch.from_numpy(X_test).to(device)).cpu().numpy()
        preds_usd = scaler_y.inverse_transform(preds_s).flatten()

    mae = float(mean_absolute_error(actual_prices, preds_usd))
    rmse = float(np.sqrt(mean_squared_error(actual_prices, preds_usd)))
    mape = float(np.mean(np.abs((actual_prices - preds_usd) / actual_prices)) * 100.0)
    dir_actual = np.sign(actual_prices[1:] - actual_prices[:-1])
    dir_pred = np.sign(preds_usd[1:] - actual_prices[:-1])
    dir_acc = float(np.mean(dir_actual == dir_pred) * 100.0)

    return {
        "preds_usd": preds_usd,
        "mae": mae,
        "rmse": rmse,
        "mape": mape,
        "dir_acc": dir_acc,
        "params": param_count,
        "train_sec": dur,
    }


def main():
    print("=" * 85)
    print("🔬 CryptoAI: Informer vs Autoformer Literatür Denetimi & 4 Finansal Transformer Testi")
    print("=" * 85)

    df = pd.read_csv('crypto_macro_dataset.csv')
    print(f"📦 Gerçek Veri Seti: {len(df):,} saatlik satır ({df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[-1]})")

    feature_cols = ['btc_close', 'btc_volume', 'eth_close', 'sp500_close', 'fear_greed_score', 'btc_rsi', 'btc_macd']
    target_col = 'btc_close'
    seq_length, test_size = 24, 168

    scaler_X, scaler_y = MinMaxScaler(), MinMaxScaler()
    train_df = df.iloc[:-test_size]
    test_df = df.iloc[-test_size - seq_length:]

    train_X_s = scaler_X.fit_transform(train_df[feature_cols].values)
    train_y_s = scaler_y.fit_transform(train_df[[target_col]].values)
    test_X_s = scaler_X.transform(test_df[feature_cols].values)
    test_y_s = scaler_y.transform(test_df[[target_col]].values)

    def create_sequences(X, y, seq_len=24):
        xs, ys = [], []
        for i in range(len(X) - seq_len):
            xs.append(X[i:i + seq_len])
            ys.append(y[i + seq_len])
        return np.array(xs, dtype=np.float32), np.array(ys, dtype=np.float32)

    X_train, y_train = create_sequences(train_X_s, train_y_s, seq_length)
    X_test, y_test = create_sequences(test_X_s, test_y_s, seq_length)
    actual_prices = scaler_y.inverse_transform(y_test).flatten()

    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    print(f"💻 Eğitim Cihazı: {device.type.upper()} | Eğitim: {X_train.shape} | Test: {X_test.shape}\n")

    specs = [
        ("Informer (Eski Hatalı)", InformerOldBuggy, {"input_dim": len(feature_cols)}, 25, False, False),
        ("Vanilla Transformer (Düzeltilmiş)", VanillaTransformerFixed, {"input_dim": len(feature_cols)}, 30, True, True),
        ("Informer (Düzeltilmiş)", InformerFixed, {"input_dim": len(feature_cols)}, 30, True, True),
        ("Autoformer (Düzeltilmiş)", AutoformerFixed, {"input_dim": len(feature_cols), "seq_len": seq_length}, 30, True, True),
        ("PatchTST (Düzeltilmiş)", PatchTSTFixed, {"input_dim": len(feature_cols), "seq_len": seq_length}, 30, True, True),
    ]

    results = {}
    for name, cls, kw, ep, sched, clip in specs:
        res = train_and_eval(
            cls, kw, X_train, y_train, X_test, actual_prices, scaler_y, device,
            epochs=ep, lr=1e-3, wd=1e-4, use_scheduler=sched, clip_grad=clip
        )
        results[name] = res
        print(
            f"  ✅ {name:<35} | Param: {res['params']:>7,} | MAE: ${res['mae']:>7.2f} | "
            f"RMSE: ${res['rmse']:>7.2f} | MAPE: %{res['mape']:.2f} | Yön: %{res['dir_acc']:.2f} | {res['train_sec']:.1f} sn"
        )

    old_inf_mae = results["Informer (Eski Hatalı)"]["mae"]
    new_inf_mae = results["Informer (Düzeltilmiş)"]["mae"]
    new_auto_mae = results["Autoformer (Düzeltilmiş)"]["mae"]
    old_ratio = old_inf_mae / new_auto_mae
    new_ratio = new_inf_mae / new_auto_mae
    inf_imp_pct = ((old_inf_mae - new_inf_mae) / old_inf_mae) * 100.0

    print("\n" + "=" * 85)
    print(f"📉 Informer İyileşmesi (Eski -> Düzeltilmiş): ${old_inf_mae:.2f} -> ${new_inf_mae:.2f} (%{inf_imp_pct:.1f} hata azalması)")
    print(f"⚖️ Informer / Autoformer MAE Oranı:")
    print(f"   • Literatür (Wu vd. NeurIPS 2021 Exchange O=96 / O=192): 1.59x / 2.26x (MAE)")
    print(f"   • CryptoAI Öncesi (Eski Hatalı Kod)                  : {old_ratio:.2f}x")
    print(f"   • CryptoAI Sonrası (Düzeltilmiş Kod)                 : {new_ratio:.2f}x")
    print("=" * 85)

    # JSON kaydet
    summary_json = {
        "dataset_rows": int(len(df)),
        "test_hours": int(test_size),
        "test_start": str(test_df['timestamp'].iloc[seq_length]),
        "test_end": str(test_df['timestamp'].iloc[-1]),
        "models": {
            k: {
                "mae_usd": round(v["mae"], 2),
                "rmse_usd": round(v["rmse"], 2),
                "mape_pct": round(v["mape"], 3),
                "dir_acc_pct": round(v["dir_acc"], 2),
                "params": int(v["params"]),
                "train_sec": round(v["train_sec"], 2),
            }
            for k, v in results.items()
        },
        "informer_improvement_pct": round(inf_imp_pct, 2),
        "ratio_before_fix": round(old_ratio, 2),
        "ratio_after_fix": round(new_ratio, 2),
    }
    with open("transformers_audit_results.json", "w", encoding="utf-8") as f:
        json.dump(summary_json, f, ensure_ascii=False, indent=2)

    # GRAFİK 1: Düzeltme Öncesi/Sonrası MAE & Literatür Oran Kıyaslaması
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.4), facecolor='white')

    bar_names = [
        'Informer\n(Eski Hatalı)',
        'Vanilla\n(Düzeltilmiş)',
        'Informer\n(Düzeltilmiş)',
        'Autoformer\n(Düzeltilmiş)',
        'PatchTST\n(Düzeltilmiş)',
    ]
    bar_vals = [
        results["Informer (Eski Hatalı)"]["mae"],
        results["Vanilla Transformer (Düzeltilmiş)"]["mae"],
        results["Informer (Düzeltilmiş)"]["mae"],
        results["Autoformer (Düzeltilmiş)"]["mae"],
        results["PatchTST (Düzeltilmiş)"]["mae"],
    ]
    bar_cols = ['#E53935', '#5C6BC0', '#00C853', '#2E7D32', '#1E88E5']
    b1 = ax1.bar(bar_names, bar_vals, color=bar_cols, width=0.55, edgecolor='#111111', linewidth=1.1)
    ax1.set_title('Informer Düzeltmesi & 4 Finansal Transformer MAE ($)', fontsize=11.5, fontweight='bold', pad=10)
    ax1.set_ylabel('Ortalama Mutlak Hata (MAE $)', fontsize=10, fontweight='bold')
    ax1.set_ylim(0, max(bar_vals) * 1.22)
    ax1.grid(axis='y', linestyle=':', alpha=0.6)
    for bar, v in zip(b1, bar_vals):
        ax1.text(bar.get_x() + bar.get_width() / 2, v + max(bar_vals) * 0.02, f"${v:.1f}", ha='center', fontweight='bold', fontsize=9.5)

    ratio_labels = [
        'Literatür\nExchange O=96\n(MAE Oranı)',
        'Literatür\nExchange O=192\n(MAE Oranı)',
        'CryptoAI Eski\n(Hatalı Kod\nd_ff=2048)',
        'CryptoAI Yeni\n(Düzeltilmiş\nInformer)',
    ]
    ratio_vals = [1.59, 2.26, old_ratio, new_ratio]
    ratio_cols = ['#78909C', '#546E7A', '#E53935', '#00C853']
    b2 = ax2.bar(ratio_labels, ratio_vals, color=ratio_cols, width=0.48, edgecolor='#111111', linewidth=1.1)
    ax2.axhline(1.0, color='#111111', linestyle='--', linewidth=1.3, label='Eşitlik Sınırı (1.0x)')
    ax2.set_title('Informer / Autoformer MAE Oranı:\nLiteratür vs. CryptoAI (Önce & Sonra)', fontsize=11.5, fontweight='bold', pad=10)
    ax2.set_ylabel('Hata Oranı (Informer MAE / Autoformer MAE)', fontsize=10, fontweight='bold')
    ax2.set_ylim(0, max(ratio_vals) * 1.28)
    ax2.grid(axis='y', linestyle=':', alpha=0.6)
    ax2.legend(loc='upper right', fontsize=9)
    for bar, v in zip(b2, ratio_vals):
        ax2.text(bar.get_x() + bar.get_width() / 2, v + max(ratio_vals) * 0.03, f"{v:.2f}x", ha='center', fontweight='bold', fontsize=10)

    plt.tight_layout()
    plt.savefig('informer_duzeltme_karsilastirma.png', dpi=300)
    plt.close()

    # GRAFİK 2: 4 Düzeltilmiş Finansal Transformer'ın 168 Saatlik Canlı Tahmin Eğrileri
    fig, ax = plt.subplots(figsize=(14, 5.8), facecolor='white')
    hours = np.arange(1, test_size + 1)
    ax.plot(hours, actual_prices, color='#111111', linewidth=2.3, label='Gerçek Bitcoin Fiyatı ($)')
    ax.plot(hours, results["Vanilla Transformer (Düzeltilmiş)"]["preds_usd"], color='#5C6BC0', linestyle=':', linewidth=1.6,
            label=f"Vanilla (${results['Vanilla Transformer (Düzeltilmiş)']['mae']:.1f})")
    ax.plot(hours, results["Informer (Düzeltilmiş)"]["preds_usd"], color='#00C853', linestyle='--', linewidth=1.9,
            label=f"Informer Düzeltilmiş (${results['Informer (Düzeltilmiş)']['mae']:.1f})")
    ax.plot(hours, results["Autoformer (Düzeltilmiş)"]["preds_usd"], color='#FB8C00', linestyle='-.', linewidth=1.8,
            label=f"Autoformer (${results['Autoformer (Düzeltilmiş)']['mae']:.1f})")
    ax.plot(hours, results["PatchTST (Düzeltilmiş)"]["preds_usd"], color='#1E88E5', linestyle='-', linewidth=2.0,
            label=f"PatchTST (${results['PatchTST (Düzeltilmiş)']['mae']:.1f})")

    ax.set_title('Düzeltilmiş Finansal Transformer Mimarilerinin 168 Saatlik Gerçek Bitcoin Fiyat Tahminleri', fontsize=12.5, fontweight='bold', pad=10)
    ax.set_xlabel('Test Saati (Son 168 Saatlik Gerçek Veri)', fontsize=10.5, fontweight='bold')
    ax.set_ylabel('Bitcoin Fiyatı ($)', fontsize=10.5, fontweight='bold')
    ax.grid(True, linestyle=':', alpha=0.6)
    ax.legend(loc='best', fontsize=9.8, frameon=True)
    plt.tight_layout()
    plt.savefig('finansal_transformer_duzeltilmis_tahminler.png', dpi=300)
    plt.close()

    print("\n✅ Grafikler kaydedildi: 'informer_duzeltme_karsilastirma.png' & 'finansal_transformer_duzeltilmis_tahminler.png'")
    print("✅ Sonuçlar kaydedildi: 'transformers_audit_results.json'")


if __name__ == "__main__":
    main()
