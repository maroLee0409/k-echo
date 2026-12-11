"""기준 전망용 베이지안 VAR: Minnesota + 계수 합 사전분포를 더미 관측으로 넣는다(Bańbura–Giannone–Reichlin 2010).

y_t = Σ_{l=1..p} A_l y_{t−l} + C d_t + u_t, d_t = [1, 2~12월 더미]. 상수·월 더미에는 사전분포가 없다(평탄).
"""
from statistics import NormalDist

import numpy as np
import pandas as pd
from statsmodels.tsa.vector_ar.var_model import ma_rep

from kecho.model import dummies


def det(idx, spec):
    c = np.ones((len(idx), 1))
    return np.column_stack([c, dummies(idx)]) if spec["seasonal_dummies"] else c


def fit(df, spec):
    """→ (B, S). B = ((K·p + 결정항) × K) 사후평균 계수, 열 순서 [y_{t−1}, …, y_{t−p}, 상수, 월 더미]. S = 잔차 공분산(K × K)."""
    p, lam, tau = (spec["bvar"][k] for k in ("lags", "lambda", "tau"))
    y = df.to_numpy()
    n, K = y.shape
    D = det(df.index[p:], spec)
    d = D.shape[1]
    X = np.column_stack([y[p - 1 - l:n - 1 - l] for l in range(p)] + [D])
    sig = np.empty(K)  # 변수별 AR(p) 잔차 표준편차(자유도 보정)
    for i in range(K):
        Z = np.column_stack([np.ones(n - p)] + [y[p - 1 - l:n - 1 - l, i] for l in range(p)])
        r = y[p:, i] - Z @ np.linalg.lstsq(Z, y[p:, i], rcond=None)[0]
        sig[i] = np.sqrt(r @ r / (n - 2 * p - 1))
    mu = y[:p].mean(0)
    Yd = np.vstack([np.diag(sig) / lam, np.zeros((K * (p - 1), K)), np.diag(sig), np.diag(mu) / tau])
    Xd = np.vstack([np.hstack([np.kron(np.diag(np.arange(1.0, p + 1)), np.diag(sig)) / lam, np.zeros((K * p, d))]),
                    np.zeros((K, K * p + d)),
                    np.hstack([np.kron(np.ones((1, p)), np.diag(mu)) / tau, np.zeros((K, d))])])
    Ys, Xs = np.vstack([y[p:], Yd]), np.vstack([X, Xd])
    B = np.linalg.lstsq(Xs, Ys, rcond=None)[0]
    U = Ys - Xs @ B
    return B, U.T @ U / (len(Ys) - Xs.shape[1])


def forecast(B, S, df, spec):
    """h = 0..horizons(h = 0 = 표본 다음 달). (기간 라벨, 평균, 68% 하·상, 90% 하·상), 배열은 (h+1, K)."""
    p, steps = spec["bvar"]["lags"], spec["horizons"] + 1
    y = df.to_numpy()
    K = y.shape[1]
    coefs = np.array([B[l * K:(l + 1) * K].T for l in range(p)])  # coefs[l][i, j] = 식 i의 y_{t−l−1, j} 계수
    fut = pd.period_range(df.index[-1] + 1, periods=steps, freq="M")
    hist, mean = list(y[-p:][::-1]), []  # hist[l] = y_{t−1−l}
    for x in det(fut, spec) @ B[K * p:]:
        m = x + sum(A @ h for A, h in zip(coefs, hist))
        mean.append(m)
        hist = [m] + hist[:-1]
    mean, phi = np.array(mean), ma_rep(coefs, spec["horizons"])
    # ponytail: 구간은 충격만 반영하고 계수 추정 오차는 뺀다. 적중률이 무너지면 사후 모의로 바꾼다.
    mse = np.cumsum(np.einsum("hij,jk,hlk->hil", phi, S, phi), axis=0)
    sd = np.sqrt(np.diagonal(mse, axis1=1, axis2=2))
    z68, z90 = NormalDist().inv_cdf(0.84), NormalDist().inv_cdf(0.95)
    return [str(q) for q in fut], mean, mean - z68 * sd, mean + z68 * sd, mean - z90 * sd, mean + z90 * sd
