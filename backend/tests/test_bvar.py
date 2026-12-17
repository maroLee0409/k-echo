"""기준 전망 BVAR(bvar.py) 점검 (네트워크·DB 없음).

실행: cd backend && .venv/bin/python tests/test_bvar.py
"""
import os
import sys
from statistics import NormalDist

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kecho import bvar  # noqa: E402
from kecho.model import SPEC, dummies  # noqa: E402

K = 3


def synth(T=150, seed=3):
    """3변수 VAR(1) 합성 데이터(2000-01~)."""
    rng = np.random.default_rng(seed)
    A = 0.5 * np.eye(K) + 0.1 * np.eye(K, k=-1)
    y = np.zeros((T, K))
    for t in range(1, T):
        y[t] = A @ y[t - 1] + rng.standard_normal(K)
    return pd.DataFrame(y, index=pd.period_range("2000-01", periods=T, freq="M"), columns=list("abc"))


DF = synth()


def spec_of(p=2, lam=0.2, tau=1.0, seasonal=True):
    return dict(SPEC, bvar={"lags": p, "lambda": lam, "tau": tau}, seasonal_dummies=seasonal)


def design(df, p, seasonal=True):
    """독립 설계 행렬: 행마다 [y_{t−1}, …, y_{t−p}, 1, (월 더미)]. → (Y, X)"""
    y, idx = df.to_numpy(), df.index
    X = []
    for t in range(p, len(y)):
        row = [x for l in range(1, p + 1) for x in y[t - l]] + [1.0]
        if seasonal:
            row += [float(idx[t].month == m) for m in range(2, 13)]
        X.append(row)
    return y[p:], np.array(X)


def test_flat_prior_is_ols():
    """lambda, tau가 아주 크면 사전분포가 사라져 같은 p의 OLS와 같다."""
    spec = spec_of(p=2, lam=1e6, tau=1e6)
    B, S = bvar.fit(DF, spec)
    Y, X = design(DF, 2)
    ols = np.linalg.lstsq(X, Y, rcond=None)[0]
    assert B.shape == (K * 2 + 12, K) == ols.shape
    assert np.allclose(B, ols, atol=1e-6), np.abs(B - ols).max()
    assert S.shape == (K, K) and np.allclose(S, S.T)


def test_dummy_observations_reference():
    """더미 관측을 행 하나씩 만들어 정규방정식으로 푼 B, S와 fit이 같다(bvar 코드를 쓰지 않는 참조)."""
    p, lam, tau = 3, 0.3, 0.7
    spec = spec_of(p, lam, tau)
    y, n, d = DF.to_numpy(), len(DF), K * p + 12
    sig = []
    for i in range(K):                                     # 변수별 AR(p) 잔차 표준편차, 자유도 n − p − (p + 1)
        Z = np.array([[1.0] + [y[t - l, i] for l in range(1, p + 1)] for t in range(p, n)])
        r = y[p:, i] - Z @ np.linalg.solve(Z.T @ Z, Z.T @ y[p:, i])
        sig.append(np.sqrt(r @ r / (n - p - p - 1)))
    mu = y[:p].mean(0)
    Y, X = design(DF, p)
    Y, X = list(Y), list(X)
    for l in range(1, p + 1):                              # Minnesota: 자기 1차 시차 사전평균 1, 시차 l이면 분산 ∝ 1/l
        for i in range(K):
            x = np.zeros(d)
            x[(l - 1) * K + i] = l * sig[i] / lam
            X.append(x)
            Y.append([sig[i] / lam if (l == 1 and j == i) else 0.0 for j in range(K)])
    for i in range(K):                                     # 공분산
        X.append(np.zeros(d))
        Y.append([sig[i] if j == i else 0.0 for j in range(K)])
    for i in range(K):                                     # 계수 합
        x = np.zeros(d)
        for l in range(p):
            x[l * K + i] = mu[i] / tau
        X.append(x)
        Y.append([mu[i] / tau if j == i else 0.0 for j in range(K)])
    X, Y = np.array(X), np.array(Y)
    B_ref = np.linalg.solve(X.T @ X, X.T @ Y)
    U = Y - X @ B_ref
    S_ref = U.T @ U / (len(Y) - d)
    B, S = bvar.fit(DF, spec)
    assert np.allclose(B, B_ref, atol=1e-7), np.abs(B - B_ref).max()
    assert np.allclose(S, S_ref, atol=1e-7), np.abs(S - S_ref).max()


def test_tight_prior_is_random_walk():
    """lambda, tau → 0이면 전망 평균이 마지막 관측값에 가깝다(월 더미 없이 상수만: 상수는 평탄이라 표본 평균 변화만큼 움직인다)."""
    spec = spec_of(p=2, lam=1e-4, tau=1e-4, seasonal=False)
    B, S = bvar.fit(DF, spec)
    assert np.allclose(B[:K], np.eye(K), atol=1e-4) and np.abs(B[K:2 * K]).max() < 1e-4
    _, mean, *_ = bvar.forecast(B, S, DF, spec)
    last = DF.to_numpy()[-1]
    assert np.abs(mean[0] - last).max() < 0.1 and np.abs(mean - last).max() < 0.6, np.abs(mean - last).max()
    free = spec_of(p=2, lam=1e6, tau=1e6, seasonal=False)
    loose = bvar.forecast(*bvar.fit(DF, free), DF, free)[1]
    assert np.abs(loose[0] - last).max() > np.abs(mean[0] - last).max()   # 축소가 없으면 평균으로 되돌아가 첫 달부터 멀어진다


def test_forecast_intervals():
    """p = 1: 평균은 직접 반복한 값, h달째 sd = sqrt(diag Σ_j A^j S A^j'), 구간은 mean에 대칭이고 h가 크면 넓다."""
    spec = spec_of(p=1)
    B, S = bvar.fit(DF, spec)
    periods, mean, lo68, hi68, lo90, hi90 = bvar.forecast(B, S, DF, spec)
    steps = spec["horizons"] + 1
    assert periods[0] == str(DF.index[-1] + 1) and len(periods) == steps and mean.shape == (steps, K)
    A, C = B[:K].T, B[K:]
    x0 = np.r_[1.0, dummies(pd.period_range(DF.index[-1] + 1, periods=1, freq="M"))[0]]
    assert np.allclose(mean[0], x0 @ C + A @ DF.to_numpy()[-1])
    assert np.allclose(mean[1], np.r_[1.0, dummies(pd.period_range(DF.index[-1] + 2, periods=1, freq="M"))[0]] @ C + A @ mean[0])
    z68, z90 = NormalDist().inv_cdf(0.84), NormalDist().inv_cdf(0.95)
    P, mse, prev = np.eye(K), np.zeros((K, K)), 0
    for h in range(steps):
        mse = mse + P @ S @ P.T
        sd = np.sqrt(np.diag(mse))
        for lo, hi, z in ((lo68, hi68, z68), (lo90, hi90, z90)):
            assert np.allclose(hi[h] - mean[h], z * sd) and np.allclose(mean[h] - lo[h], z * sd), h
        assert (sd >= prev).all()
        prev, P = sd, A @ P
    assert (hi68[-1] - lo68[-1] > hi68[0] - lo68[0]).all() and (hi90 > hi68).all()


def test_shrinkage_direction():
    """lambda가 작을수록 '자기 1차 시차' 밖 계수의 절댓값 합이 줄어든다."""
    sums = []
    for lam in (1.0, 0.1, 0.01):
        B = bvar.fit(DF, spec_of(p=2, lam=lam, tau=1e6))[0][:2 * K]
        off = np.abs(B).sum() - np.abs(np.diag(B[:K])).sum()
        sums.append(off)
    assert sums[0] > sums[1] > sums[2], sums


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
