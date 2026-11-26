"""Inference cost of a trained model C: posts per second on GPU and CPU, and model size."""

import time

import numpy as np
import torch

from app.ml.training.content_understanding.model_c.train import predict


def throughput(model, prep, cfg, idx: np.ndarray, device: str, batch_size: int = 256) -> float:
    model.to(device)
    predict(model, prep, idx[:batch_size], cfg, device, batch_size)  # warm-up
    if device.startswith("cuda"):
        torch.cuda.synchronize()
    t0 = time.time()
    predict(model, prep, idx, cfg, device, batch_size)
    if device.startswith("cuda"):
        torch.cuda.synchronize()
    return len(idx) / (time.time() - t0)


def size(model) -> dict:
    total = sum(p.numel() for p in model.parameters())
    trained = sum(p.numel() for p in model.parameters() if p.requires_grad)
    return {
        "params_total": int(total),
        "params_trained": int(trained),
        "fp16_mb_total": round(total * 2 / 1e6, 1),
        "fp16_mb_trained": round(trained * 2 / 1e6, 2),
    }
