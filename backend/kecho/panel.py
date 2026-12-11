"""기준 시점(as-of) 월간 패널: 변환(100·ln 또는 그대로), 단월 공백 보간, 들쭉날쭉한 끝 자르기."""
import numpy as np
import pandas as pd

from kecho.ingest import asof
from kecho.series import SERIES

START = "2000-01"


def panel(con, ids, when="9999-12-31"):
    """when 시점에 알 수 있던 값으로 만든 패널(열 = ids 순서, 변환 후 값)과 보간한 [(시리즈, 기간)]."""
    return assemble(load(con, ids, when))


def load(con, ids, when="9999-12-31"):
    """when 시점에 알 수 있던 START 이후 원자료 {시리즈: {기간: 값}} (ids 순서)."""
    raw = {}
    for s in ids:
        raw[s] = {p: v for p, v in asof(con, s, when).items() if p >= START}
        if not raw[s]:
            raise ValueError("%s: %s 기준 %s 이후 관측이 없다" % (s, when, START))
    return raw


def assemble(raw, end=None):
    """원자료 → (패널, 보간 목록). end('YYYY-MM')가 있으면 그 뒤 관측을 먼저 버린다: 보간이 end 뒤 값을 쓸 수 없다.

    끝 = 모든 시리즈에 값이 있는 마지막 달(이후는 채우지 않고 자른다).
    단월 공백은 변환 후 값을 선형보간하고 기록한다. 연속 2개월 이상이거나 첫 달 공백이면 예외.
    """
    if end is not None:
        raw = {s: {p: v for p, v in o.items() if p <= end} for s, o in raw.items()}
    ids = list(raw)
    last = max(set.intersection(*(set(o) for o in raw.values())))
    idx = pd.period_range(START, last, freq="M")
    df = pd.DataFrame({s: [raw[s].get(str(p), np.nan) for p in idx] for s in ids}, index=idx)
    for s in ids:
        if SERIES[s][2] == "log":
            if (df[s] <= 0).any():
                raise ValueError("%s: 0 이하 값은 로그를 취할 수 없다" % s)
            df[s] = 100 * np.log(df[s])
    imputed = []
    for s in ids:
        miss = df[s].isna().to_numpy()
        for i in np.flatnonzero(miss):  # 끝 달은 정의상 결측이 아니라 i + 1이 늘 있다
            if i == 0 or miss[i - 1] or miss[i + 1]:
                raise ValueError("%s %s: 보간할 수 없는 공백(연속 2개월 이상 또는 첫 달)" % (s, idx[i]))
            imputed.append((s, str(idx[i])))
    return df.interpolate(), imputed
