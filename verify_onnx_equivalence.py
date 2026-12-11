# -*- coding: utf-8 -*-
"""
CryptoAI: Şampiyon AutoformerONNX (Seri Ayrıştırma + Matris-DFT)
PyTorch vs ONNX (FP32 & INT8) Tek-Dosya İhraç ve Birebir Sayısal Eşdeğerlik Doğrulaması
Tamamen gerçek crypto_macro_dataset.csv verisi üzerinde çalışır (sahte/mock veri içermez).
Ahmet Faruk'un mobil / FastAPI entegrasyonu için tek-dosya ONNX ve scaler metadata üretir.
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
import onnx
import onnxruntime as ort
from onnxruntime.quantization import quantize_dynamic, QuantType
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.rcParams['text.parse_math'] = False

warnings.filterwarnings('ignore')

# Deterministik tekrarlanabilirlik
torch.manual_seed(42)
np.random.seed(42)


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


class AutoformerONNX(nn.Module):
    """
    Wu vd. (NeurIPS 2021) Autoformer mimarisinin ONNX Opset 17 uyumlu versiyonu.
    torch.fft.rfft/irfft yerine sabit seq_len=24 için önceden hesaplanmış Hermisyen DFT/IDFT
    matris tamponları kullanarak rFFT ile matematiksel olarak birebir eşdeğer işlem yapar.
    """
    def __init__(self, input_dim=7, seq_len=24, d_model=64, nhead=4, dim_feedforward=128, dropout=0.1):
        super().__init__()
        self.seq_len = seq_len
        self.avg_pool = nn.AvgPool1d(kernel_size=5, stride=1, padding=2)
        self.proj_s = nn.Linear(input_dim, d_model)
        self.pe = PositionalEncoding(d_model, max_len=seq_len)
        self.enc_s = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=dim_feedforward,
            dropout=dropout,
            batch_first=True,
            activation='gelu',
        )
        self.freq_proj = nn.Linear(d_model, d_model)
        self.seasonal_head = nn.Linear(d_model, 1)
        self.trend_head = nn.Sequential(
            nn.Linear(seq_len * input_dim, 64),
            nn.GELU(),
            nn.Linear(64, 1),
        )

        # Sabit seq_len için Hermisyen DFT / IDFT matris tamponları (K = seq_len // 2 + 1 = 13)
        k_bins = seq_len // 2 + 1
        n_idx = torch.arange(seq_len, dtype=torch.float32)
        k_idx = torch.arange(k_bins, dtype=torch.float32)
        ang = 2.0 * math.pi * torch.outer(k_idx, n_idx) / float(seq_len)

        dft_cos_fwd = torch.cos(ang)       # [K, N]
        dft_sin_fwd = -torch.sin(ang)      # [K, N]

        w = torch.full((k_bins,), 2.0 / float(seq_len), dtype=torch.float32)
        w[0] = 1.0 / float(seq_len)
        if seq_len % 2 == 0:
            w[-1] = 1.0 / float(seq_len)

        dft_cos_inv = torch.cos(ang.T) * w   # [N, K]
        dft_sin_inv = -torch.sin(ang.T) * w  # [N, K]

        self.register_buffer('dft_cos_fwd', dft_cos_fwd)
        self.register_buffer('dft_sin_fwd', dft_sin_fwd)
        self.register_buffer('dft_cos_inv', dft_cos_inv)
        self.register_buffer('dft_sin_inv', dft_sin_inv)

    def spectral_autocorrelation_matrix(self, s_h):
        s_re = torch.matmul(self.dft_cos_fwd, s_h)
        s_im = torch.matmul(self.dft_sin_fwd, s_h)
        power = torch.sqrt(s_re * s_re + s_im * s_im + 1e-12)
        return torch.matmul(self.dft_cos_inv, s_re * power) + torch.matmul(self.dft_sin_inv, s_im * power)

    def forward(self, x):
        B = x.size(0)
        trend = self.avg_pool(x.transpose(1, 2)).transpose(1, 2)
        seasonal = x - trend

        s_h = self.pe(self.proj_s(seasonal))
        s_autocorr = self.spectral_autocorrelation_matrix(s_h)
        s_h = self.enc_s(s_h + 0.1 * self.freq_proj(s_autocorr))
        seasonal_pred = self.seasonal_head(s_h[:, -1, :])

        trend_pred = self.trend_head(trend.reshape(B, -1))
        return trend_pred + seasonal_pred


def main():
    print("=" * 84)
    print("🚀 CryptoAI: Şampiyon AutoformerONNX — PyTorch vs ONNX (FP32 & INT8) Doğrulama Süreci")
    print("=" * 84)

    # 1. Gerçek Veri Yükleme
    df = pd.read_csv('crypto_macro_dataset.csv')
    print(f"📦 Veri Seti Yüklendi: {len(df):,} saatlik satır ({df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[-1]})")

    feature_cols = ['btc_close', 'btc_volume', 'eth_close', 'sp500_close', 'fear_greed_score', 'btc_rsi', 'btc_macd']
    target_col = 'btc_close'
    seq_length = 24
    test_size = 168

    # Sızıntısız (Zero Data Leakage) Min-Max Normalizasyonu
    scaler_X = MinMaxScaler()
    scaler_y = MinMaxScaler()

    train_df = df.iloc[:-test_size]
    test_df = df.iloc[-test_size - seq_length:]

    train_X_scaled = scaler_X.fit_transform(train_df[feature_cols].values)
    train_y_scaled = scaler_y.fit_transform(train_df[[target_col]].values)
    test_X_scaled = scaler_X.transform(test_df[feature_cols].values)
    test_y_scaled = scaler_y.transform(test_df[[target_col]].values)

    def create_sequences(X, y, seq_len=24):
        xs, ys = [], []
        for i in range(len(X) - seq_len):
            xs.append(X[i:i + seq_len])
            ys.append(y[i + seq_len])
        return np.array(xs, dtype=np.float32), np.array(ys, dtype=np.float32)

    X_train, y_train = create_sequences(train_X_scaled, train_y_scaled, seq_length)
    X_test, y_test = create_sequences(test_X_scaled, test_y_scaled, seq_length)
    test_timestamps = test_df['timestamp'].iloc[seq_length:].values
    actual_prices = scaler_y.inverse_transform(y_test).flatten()

    print(f"✅ Eğitim Tensörü: {X_train.shape} | Test Tensörü: {X_test.shape} (Gerçek 168 saatlik pencere)")

    # 2. Şampiyon AutoformerONNX Modelini Eğit (fix_and_compare_transformers.py ile birebir: 30 epoch, AdamW + CosineAnnealingLR)
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    torch.manual_seed(42)
    np.random.seed(42)
    model = AutoformerONNX(
        input_dim=len(feature_cols),
        seq_len=seq_length,
        d_model=64,
        nhead=4,
        dim_feedforward=128,
        dropout=0.1,
    ).to(device)
    param_count = int(sum(p.numel() for p in model.parameters()))

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(X_train), torch.from_numpy(y_train)),
        batch_size=256,
        shuffle=True,
    )
    epochs = 30
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    criterion = nn.MSELoss()

    t_train0 = time.perf_counter()
    model.train()
    for _ in range(epochs):
        for bx, by in train_loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            loss = criterion(model(bx), by)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        scheduler.step()
    train_dur = time.perf_counter() - t_train0
    print(f"⏱️ PyTorch AutoformerONNX ({param_count:,} param) Eğitimi Tamamlandı ({train_dur:.2f} sn, {epochs} epoch)")

    model_cpu = model.to('cpu').eval()

    # Matris-DFT vs torch.fft.rfft/irfft Matematiksel Eşdeğerlik Kontrolü
    with torch.no_grad():
        x_sample = torch.from_numpy(X_test[:16])
        trend_s = model_cpu.avg_pool(x_sample.transpose(1, 2)).transpose(1, 2)
        s_h_sample = model_cpu.pe(model_cpu.proj_s(x_sample - trend_s))
        autocorr_matrix = model_cpu.spectral_autocorrelation_matrix(s_h_sample)
        s_fft = torch.fft.rfft(s_h_sample, dim=1)
        autocorr_rfft = torch.fft.irfft(s_fft * torch.abs(s_fft), n=seq_length, dim=1)
        dft_max_abs_diff = float((autocorr_matrix - autocorr_rfft).abs().max().item())
    print(f"🔬 Matris-DFT vs. torch.fft.rfft/irfft Maksimum Fark: {dft_max_abs_diff:.4e}")

    pt_checkpoint_path = "crypto_autoformer_fp32.pt"
    onnx_fp32_path = "crypto_autoformer_fp32.onnx"
    onnx_int8_path = "crypto_autoformer_int8.onnx"
    scaler_meta_path = "crypto_autoformer_scaler_meta.json"

    torch.save(model_cpu.state_dict(), pt_checkpoint_path)

    # Scaler Metadata JSON kaydet (Mobil / FastAPI entegrasyonu için)
    scaler_meta = {
        "model_name": "AutoformerONNX",
        "param_count": param_count,
        "model_file": onnx_fp32_path,
        "input_name": "input_sequence",
        "output_name": "predicted_price",
        "input_shape": [1, seq_length, len(feature_cols)],
        "feature_cols": feature_cols,
        "target_col": target_col,
        "seq_length": seq_length,
        "trained_until_timestamp": str(train_df['timestamp'].iloc[-1]),
        "scaler_X_min": [float(v) for v in scaler_X.data_min_],
        "scaler_X_max": [float(v) for v in scaler_X.data_max_],
        "scaler_y_min": float(scaler_y.data_min_[0]),
        "scaler_y_max": float(scaler_y.data_max_[0]),
    }
    with open(scaler_meta_path, "w", encoding="utf-8") as f:
        json.dump(scaler_meta, f, ensure_ascii=False, indent=2)

    # Eski .onnx.data kalıntılarını temizle
    for sidecar in [onnx_fp32_path + ".data", onnx_int8_path + ".data"]:
        if os.path.exists(sidecar):
            os.remove(sidecar)

    # 3. Düzeltilmiş Tek-Dosya (Self-Contained) ONNX İhracı
    dummy_input = torch.randn(1, seq_length, len(feature_cols), dtype=torch.float32)
    try:
        torch.onnx.export(
            model_cpu,
            dummy_input,
            onnx_fp32_path,
            export_params=True,
            opset_version=17,
            do_constant_folding=True,
            input_names=['input_sequence'],
            output_names=['predicted_price'],
            dynamic_axes={'input_sequence': {0: 'batch_size'}, 'predicted_price': {0: 'batch_size'}},
            dynamo=False,
        )
        export_mode = "opset_17_legacy_single_file"
    except TypeError:
        torch.onnx.export(
            model_cpu,
            dummy_input,
            onnx_fp32_path,
            export_params=True,
            opset_version=17,
            do_constant_folding=True,
            input_names=['input_sequence'],
            output_names=['predicted_price'],
            dynamic_axes={'input_sequence': {0: 'batch_size'}, 'predicted_price': {0: 'batch_size'}},
        )
        export_mode = "opset_17_default"

    # Harici .onnx.data dosyasına bölünmeyi kesinlikle engelle ve tek dosyaya göm
    onnx_model_loaded = onnx.load(onnx_fp32_path, load_external_data=True)
    onnx.save_model(onnx_model_loaded, onnx_fp32_path, save_as_external_data=False)
    if os.path.exists(onnx_fp32_path + ".data"):
        os.remove(onnx_fp32_path + ".data")

    onnx.checker.check_model(onnx_fp32_path)
    print(f"✅ ONNX FP32 Doğrulandı ({export_mode}) | Harici .data var mı: {os.path.exists(onnx_fp32_path + '.data')}")

    # 4. ONNX INT8 Dinamik Kuantizasyon & Doğrulama
    quantize_dynamic(
        model_input=onnx_fp32_path,
        model_output=onnx_int8_path,
        weight_type=QuantType.QInt8,
    )
    onnx.checker.check_model(onnx_int8_path)
    print(f"✅ ONNX INT8 Doğrulandı | Harici .data var mı: {os.path.exists(onnx_int8_path + '.data')}")

    pt_kb = os.path.getsize(pt_checkpoint_path) / 1024
    fp32_kb = os.path.getsize(onnx_fp32_path) / 1024
    int8_kb = os.path.getsize(onnx_int8_path) / 1024

    # 5. Aynı 168 Saatlik Gerçek Test Verisi Üzerinde Çıkarım & Sayısal Eşdeğerlik Testi
    with torch.no_grad():
        pt_scaled = model_cpu(torch.from_numpy(X_test)).numpy()

    sess_opts = ort.SessionOptions()
    sess_opts.intra_op_num_threads = 1
    sess_fp32 = ort.InferenceSession(onnx_fp32_path, sess_options=sess_opts, providers=['CPUExecutionProvider'])
    sess_int8 = ort.InferenceSession(onnx_int8_path, sess_options=sess_opts, providers=['CPUExecutionProvider'])

    onnx_fp32_scaled = sess_fp32.run(['predicted_price'], {'input_sequence': X_test})[0]
    onnx_int8_scaled = sess_int8.run(['predicted_price'], {'input_sequence': X_test})[0]

    # Reel Dolar ($) değerlerine geri dönüştür
    pt_usd = scaler_y.inverse_transform(pt_scaled).flatten()
    fp32_usd = scaler_y.inverse_transform(onnx_fp32_scaled).flatten()
    int8_usd = scaler_y.inverse_transform(onnx_int8_scaled).flatten()

    diff_fp32_scaled = np.abs(pt_scaled.flatten() - onnx_fp32_scaled.flatten())
    diff_fp32_usd = np.abs(pt_usd - fp32_usd)
    diff_int8_usd = np.abs(pt_usd - int8_usd)

    allclose_fp32 = bool(np.allclose(pt_scaled, onnx_fp32_scaled, atol=1e-4))
    mae_pt = float(mean_absolute_error(actual_prices, pt_usd))
    mae_fp32 = float(mean_absolute_error(actual_prices, fp32_usd))
    mae_int8 = float(mean_absolute_error(actual_prices, int8_usd))

    rmse_pt = float(np.sqrt(mean_squared_error(actual_prices, pt_usd)))
    rmse_fp32 = float(np.sqrt(mean_squared_error(actual_prices, fp32_usd)))
    rmse_int8 = float(np.sqrt(mean_squared_error(actual_prices, int8_usd)))

    mape_pt = float(np.mean(np.abs((actual_prices - pt_usd) / actual_prices)) * 100.0)
    mape_fp32 = float(np.mean(np.abs((actual_prices - fp32_usd) / actual_prices)) * 100.0)
    mape_int8 = float(np.mean(np.abs((actual_prices - int8_usd) / actual_prices)) * 100.0)

    # 6. Tek-Örneklem CPU Çıkarım Gecikmesi (10 ısınma + 168 test örneği ortalaması)
    def benchmark_latency_ms(fn):
        for i in range(10):
            fn(X_test[i:i + 1])
        t0 = time.perf_counter()
        for i in range(len(X_test)):
            fn(X_test[i:i + 1])
        return ((time.perf_counter() - t0) / len(X_test)) * 1000.0

    with torch.no_grad():
        lat_pt = benchmark_latency_ms(lambda x: model_cpu(torch.from_numpy(x)))
    lat_fp32 = benchmark_latency_ms(lambda x: sess_fp32.run(['predicted_price'], {'input_sequence': x}))
    lat_int8 = benchmark_latency_ms(lambda x: sess_int8.run(['predicted_price'], {'input_sequence': x}))

    print("\n" + "=" * 84)
    print("📊 ÖZET DOĞRULAMA METRİKLERİ — AutoformerONNX (168 GERÇEK TEST SAATİ)")
    print("=" * 84)
    print(f"Model Mimarisi                   : AutoformerONNX ({param_count:,} parametre)")
    print(f"Boyut (.pt PyTorch)              : {pt_kb:.2f} KB")
    print(f"Boyut (ONNX FP32 - Tek Dosya)    : {fp32_kb:.2f} KB")
    print(f"Boyut (ONNX INT8 - Tek Dosya)    : {int8_kb:.2f} KB")
    print(f"Max |Matris-DFT - torch.rfft|    : {dft_max_abs_diff:.4e}")
    print(f"Max |PyTorch - ONNX_FP32| (ölçek): {diff_fp32_scaled.max():.8e} (np.allclose atol=1e-4: {allclose_fp32})")
    print(f"Max |PyTorch - ONNX_FP32| ($)    : ${diff_fp32_usd.max():.6f}")
    print(f"Mean |PyTorch - ONNX_FP32| ($)   : ${diff_fp32_usd.mean():.6f}")
    print(f"Max |PyTorch - ONNX_INT8| ($)    : ${diff_int8_usd.max():.2f}")
    print(f"Mean |PyTorch - ONNX_INT8| ($)   : ${diff_int8_usd.mean():.2f}")
    print(f"MAE (Gerçek BTC'ye Karşı)        : PyTorch=${mae_pt:.2f} | ONNX_FP32=${mae_fp32:.2f} | ONNX_INT8=${mae_int8:.2f}")
    print(f"RMSE (Gerçek BTC'ye Karşı)       : PyTorch=${rmse_pt:.2f} | ONNX_FP32=${rmse_fp32:.2f} | ONNX_INT8=${rmse_int8:.2f}")
    print(f"CPU Tek-Örneklem Gecikmesi (ms)  : PyTorch={lat_pt:.3f} ms | ONNX_FP32={lat_fp32:.3f} ms | ONNX_INT8={lat_int8:.3f} ms")

    # Son 5 saat için örneklem tablosu
    print("\n🔍 ÖRNEKLEM BAZLI KARŞILAŞTIRMA (SON 5 TEST SAATİ):")
    print(f"{'Zaman Damgası':<26} | {'Gerçek ($)':<10} | {'PyTorch ($)':<11} | {'ONNX FP32 ($)':<13} | {'|Fark FP32|':<11} | {'ONNX INT8 ($)':<13} | {'|Fark INT8|'}")
    print("-" * 112)
    sample_rows = []
    for idx in range(len(X_test) - 5, len(X_test)):
        ts_str = str(test_timestamps[idx])
        row = {
            "timestamp": ts_str,
            "actual_usd": float(actual_prices[idx]),
            "pytorch_usd": float(pt_usd[idx]),
            "onnx_fp32_usd": float(fp32_usd[idx]),
            "diff_fp32_usd": float(diff_fp32_usd[idx]),
            "onnx_int8_usd": float(int8_usd[idx]),
            "diff_int8_usd": float(diff_int8_usd[idx]),
        }
        sample_rows.append(row)
        print(
            f"{ts_str:<26} | ${row['actual_usd']:<9.2f} | ${row['pytorch_usd']:<10.2f} | "
            f"${row['onnx_fp32_usd']:<12.2f} | ${row['diff_fp32_usd']:<10.6f} | "
            f"${row['onnx_int8_usd']:<12.2f} | ${row['diff_int8_usd']:.2f}"
        )

    # Sonuçları JSON olarak kaydet
    results = {
        "model_name": "AutoformerONNX",
        "param_count": param_count,
        "dft_max_abs_diff": dft_max_abs_diff,
        "dataset_rows": int(len(df)),
        "dataset_start": str(df['timestamp'].iloc[0]),
        "dataset_end": str(df['timestamp'].iloc[-1]),
        "test_hours": int(len(X_test)),
        "test_start": str(test_timestamps[0]),
        "test_end": str(test_timestamps[-1]),
        "export_mode": export_mode,
        "onnx_fp32_file": onnx_fp32_path,
        "onnx_int8_file": onnx_int8_path,
        "scaler_meta_file": scaler_meta_path,
        "external_data_exists_fp32": bool(os.path.exists(onnx_fp32_path + ".data")),
        "external_data_exists_int8": bool(os.path.exists(onnx_int8_path + ".data")),
        "sizes_kb": {
            "pytorch_pt": round(pt_kb, 2),
            "onnx_fp32": round(fp32_kb, 2),
            "onnx_int8": round(int8_kb, 2),
        },
        "equivalence": {
            "allclose_1e4": allclose_fp32,
            "max_diff_fp32_scaled": float(diff_fp32_scaled.max()),
            "max_diff_fp32_usd": float(diff_fp32_usd.max()),
            "mean_diff_fp32_usd": float(diff_fp32_usd.mean()),
            "max_diff_int8_usd": float(diff_int8_usd.max()),
            "mean_diff_int8_usd": float(diff_int8_usd.mean()),
        },
        "mae_usd": {
            "pytorch_fp32": round(mae_pt, 2),
            "onnx_fp32": round(mae_fp32, 2),
            "onnx_int8": round(mae_int8, 2),
        },
        "rmse_usd": {
            "pytorch_fp32": round(rmse_pt, 2),
            "onnx_fp32": round(rmse_fp32, 2),
            "onnx_int8": round(rmse_int8, 2),
        },
        "mape_pct": {
            "pytorch_fp32": round(mape_pt, 2),
            "onnx_fp32": round(mape_fp32, 2),
            "onnx_int8": round(mape_int8, 2),
        },
        "latency_ms_cpu": {
            "pytorch_fp32": round(lat_pt, 3),
            "onnx_fp32": round(lat_fp32, 3),
            "onnx_int8": round(lat_int8, 3),
        },
        "last_5_samples": sample_rows,
    }
    with open("onnx_verification_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    # 7. GRAFİK 1: 168 Saatlik Birebir Tahmin Örtüşmesi & Saatlik Sayısal Sapma (300 DPI)
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8.2), facecolor='white', gridspec_kw={'height_ratios': [2, 1]})
    hours = np.arange(1, len(X_test) + 1)

    ax1.plot(hours, actual_prices, color='#111111', linewidth=2.0, label='Gerçek Bitcoin Fiyatı ($)')
    ax1.plot(hours, pt_usd, color='#1E88E5', linewidth=2.2, alpha=0.85, label=f'Orijinal PyTorch Autoformer FP32 (MAE: ${mae_pt:.2f})')
    ax1.plot(hours, fp32_usd, color='#00E676', linestyle='--', linewidth=1.8, label=f'AutoformerONNX FP32 (MAE: ${mae_fp32:.2f})')
    ax1.plot(hours, int8_usd, color='#FB8C00', linestyle=':', linewidth=1.7, label=f'AutoformerONNX INT8 (MAE: ${mae_int8:.2f})')
    ax1.set_title('CryptoAI: AutoformerONNX PyTorch vs. ONNX (FP32 & INT8) 168 Saatlik Gerçek Test Doğrulaması', fontsize=12.2, fontweight='bold', pad=10)
    ax1.set_ylabel('Bitcoin Fiyatı ($)', fontsize=10.5, fontweight='bold')
    ax1.grid(True, linestyle=':', alpha=0.6)
    ax1.legend(loc='best', fontsize=9.5, frameon=True)

    ax2.plot(hours, diff_fp32_usd, color='#00C853', linewidth=1.8, label=f'|PyTorch - AutoformerONNX FP32| (Maks: ${diff_fp32_usd.max():.5f})')
    ax2.plot(hours, diff_int8_usd, color='#E53935', linewidth=1.4, alpha=0.85, label=f'|PyTorch - AutoformerONNX INT8| (Ort: ${diff_int8_usd.mean():.2f}, Maks: ${diff_int8_usd.max():.2f})')
    ax2.set_title('Saatlik Mutlak Sayısal Fark (|Orijinal PyTorch - ONNX| $ Sapması)', fontsize=11, fontweight='bold')
    ax2.set_xlabel('Test Saati (Son 168 Saatlik Canlı Veri — 4–11 Aralık 2026)', fontsize=10.5, fontweight='bold')
    ax2.set_ylabel('Fark ($)', fontsize=10.5, fontweight='bold')
    ax2.grid(True, linestyle=':', alpha=0.6)
    ax2.legend(loc='best', fontsize=9.5, frameon=True)

    plt.tight_layout()
    plt.savefig('onnx_dogrulama_esdegerlik.png', dpi=300)
    plt.close()

    # 8. GRAFİK 2: Tek-Dosya Boyutu & CPU Çıkarım Gecikmesi Karşılaştırması (300 DPI)
    fig, (ax_l, ax_r) = plt.subplots(1, 2, figsize=(12, 5.0), facecolor='white')
    labels = ['PyTorch\nAutoformer (.pt)', 'AutoformerONNX\nFP32 (Tek Dosya)', 'AutoformerONNX\nINT8 (Dinamik)']
    sizes = [pt_kb, fp32_kb, int8_kb]
    lats = [lat_pt, lat_fp32, lat_int8]
    maes = [mae_pt, mae_fp32, mae_int8]
    cols = ['#5C6BC0', '#00C853', '#FB8C00']

    b1 = ax_l.bar(labels, sizes, color=cols, width=0.48, edgecolor='#111111', linewidth=1.1)
    ax_l.set_title('AutoformerONNX Tek-Dosya Boyutu (KB)\n(Harici .data Dosyası Yok)', fontsize=11.5, fontweight='bold', pad=10)
    ax_l.set_ylabel('Dosya Boyutu (KB)', fontsize=10.5, fontweight='bold')
    ax_l.set_ylim(0, max(sizes) * 1.25)
    ax_l.grid(axis='y', linestyle=':', alpha=0.6)
    for bar, sz in zip(b1, sizes):
        ax_l.text(bar.get_x() + bar.get_width() / 2, sz + max(sizes) * 0.02, f"{sz:.1f} KB", ha='center', fontweight='bold', fontsize=10)

    b2 = ax_r.bar(labels, lats, color=cols, width=0.48, edgecolor='#111111', linewidth=1.1)
    ax_r.set_title('Tek-Örneklem CPU Çıkarım Süresi (ms)\n& Test MAE Doğruluğu', fontsize=11.5, fontweight='bold', pad=10)
    ax_r.set_ylabel('Ortalama Gecikme (ms - Düşük İyi)', fontsize=10.5, fontweight='bold')
    ax_r.set_ylim(0, max(lats) * 1.32)
    ax_r.grid(axis='y', linestyle=':', alpha=0.6)
    for bar, lt, mv in zip(b2, lats, maes):
        ax_r.text(bar.get_x() + bar.get_width() / 2, lt + max(lats) * 0.03, f"{lt:.2f} ms\n(MAE ${mv:.1f})", ha='center', fontweight='bold', fontsize=9.2)

    plt.tight_layout()
    plt.savefig('onnx_boyut_hiz_karsilastirma.png', dpi=300)
    plt.close()

    print("\n✅ Çıktılar hazır: 'crypto_autoformer_fp32.onnx', 'crypto_autoformer_scaler_meta.json'")
    print("✅ Grafikler kaydedildi: 'onnx_dogrulama_esdegerlik.png' & 'onnx_boyut_hiz_karsilastirma.png'")
    print("✅ Detaylı metrikler kaydedildi: 'onnx_verification_results.json'")


if __name__ == "__main__":
    main()
