"""일별 사건 연구: 사건일 전후 한국 금융변수의 변화를 사건 크기(또는 사건일 여부)에 회귀.
아티팩트의 event_study 블록(미국 FOMC, 시나리오 화면과 simulate가 쓴다)과 event_studies 블록(유형 7개, TYPES).
미국 FOMC의 서프라이즈는 Jarociński–Karadi 연준 충격 pc1(ev_us_mp)이고, 2년물 환산 배수는 월간 모형의 us_mps_kappa가
아니라 같은 파일의 ev_us_mp_kappa(발표별 회귀)다. 이전 Bauer–Swanson 계열과 두 성분(순수 통화정책·정보 효과)은
event_studies.types.us_mp.variants에 비교용으로 수록한다.

윈도우 규칙(사건일 D, 영업일 = 그 결과 시리즈에 관측이 있는 날):
- next_day(한국 장 마감 후 발표): pre = D 이하 마지막 관측, post_k = D 다음 k번째 관측.
- same_day(한국 장중 발표): pre = D 전 마지막 관측, post_k = D 이후(D 포함) k번째 관측.
변화 = 100·ln(post_k / pre)(log, %) 또는 post_k − pre(level, %p) 또는 pre 다음 날부터 post_k까지 값의 합(sum, %).
어느 끝이든 없으면 그 시리즈·k에서 뺀다. 결과 시리즈마다 시작일이 달라 사건 유형이 같아도 n이 다르다.
방법: size = 사건별 변화를 상수와 크기에 회귀(HC1). dummy = 표본의 모든 영업일에서 시작하는 변화를 상수와
사건일 지시변수에, daily = 값이 있는 모든 날의 변화를 상수와 그날 값에 회귀. 둘은 k일 윈도우가 날마다 겹쳐
HAC(Bartlett, k−1 시차, 소표본 보정; k = 1은 HC1).
"""
import bisect
import math
import warnings

import numpy as np
from statsmodels.regression.linear_model import OLS

from kecho.ingest import asof
from kecho.issues import RETIRED
from kecho.model import DIGITS, rnd
from kecho.series import LABELS, SERIES

INSTRUMENT = "ev_us_mp"
KAPPA = "ev_us_mp_kappa"   # {마지막 발표 달: 발표 30분 윈도우 2년물 변화 ~ INSTRUMENT 기울기}
COMPARE = ("us_mps_fomc", "us_mps_kappa", "ev_us_mp_pure", "ev_us_mp_info")   # variants용. DB에 있을 때만 수록한다
OUTCOMES = ["kr_fx_d", "kr_fx_jpy_d", "kr_fx_cny_d", "kr_rate3_d", "kr_rate10_d", "kr_cd_d", "kr_kospi_d", "kr_kosdaq_d", "kr_fflow_d",
            "kr_corp_aa_d", "kr_spread_aa_d", "kr_spread_bbb_d"]   # 표시 순서
GROUPS = {"market": ("시장", "사건이 가장 먼저 닿는 전달 통로다. 환율, 금리, 주가, 외국인 주식 자금이 여기에 든다."),
          "household": ("가계", "소비 심리, 대출 금리, 소비다. 일별 데이터가 없어 월간 지표로 본다."),
          "firm": ("기업", "자금 조달 금리와 신용 위험의 값(스프레드), 체감 경기, 수출이다."),
          "government": ("정부", "기준금리 결정과 외환보유액이다. 사건에 대한 정책 대응이 여기에 나타난다."),
          "people": ("국민", "물가, 고용, 성장이다. 월간·분기 지표라 가장 늦게 움직인다.")}
NAMES = {"kr_rate3_d": "국고채 3년 금리", "kr_rate10_d": "국고채 10년 금리", "kr_fx_d": "원/달러 환율"}   # 사건 연구 안에서만 쓰는 이름(LABELS를 덮는다)
META = {   # 결과변수 → (분류, 설명). 표시 이름은 NAMES, LABELS(저장 시리즈), DERIVED(파생) 순
    "kr_cd_d": ("market", "변동금리 대출의 기준 금리 가운데 하나다. 관측일 넷 중 사흘은 전날과 값이 같아 하루 반응은 작게 나오고 몇 주에 걸쳐 움직인다."),
    "kr_corp_aa_d": ("firm", "우량 기업의 3년 차입 금리다."),
    "kr_spread_aa_d": ("firm", "회사채 AA- 3년 금리에서 국고채 3년 금리를 뺀 값이다. 회사채 금리는 같은 날 국고채 금리 변화의 약 0.9배만 움직여 왔다(2003년 이후 일별). 그래서 국고채 금리가 오르는 날에는 스프레드가 조금 줄어든다."),
    "kr_spread_bbb_d": ("firm", "비우량 기업 기준이다. 계산과 읽는 법은 신용 스프레드 AA-와 같다."),
    "kr_kospi_d": ("market", ""), "kr_kosdaq_d": ("market", ""),
    "kr_rate3_d": ("market", ""), "kr_rate10_d": ("market", ""),
    "kr_fx_d": ("market", ""),
    "kr_fx_jpy_d": ("market", "하나은행 고시 환율이다(원/달러·원/위안은 종가)."),
    "kr_fx_cny_d": ("market", ""),
    "kr_fflow_d": ("market", "사건 윈도우의 k영업일 동안 외국인이 유가증권시장에서 순매수한 금액을 날마다 직전 영업일 시가총액으로 나눠 "
                               "더한 값이다(양수 = 순매수)."),
}


def diff(a, b):
    """두 {날짜: 값}이 모두 있는 날의 a − b."""
    return {d: a[d] - b[d] for d in a.keys() & b.keys()}


def ratio(a, b):
    """100·a/b: a의 날짜마다 그날 전 b의 마지막 관측(직전 영업일)이 분모. 분모가 없는 날은 뺀다."""
    ds, out = sorted(b), {}
    for d, x in a.items():
        i = bisect.bisect_left(ds, d)
        if i:
            out[d] = 100 * x / b[ds[i - 1]]
    return out


# 파생 결과변수(저장하지 않고 load가 as-of 원자료에서 만든다): id → (표시 이름, 변환, 계산, 원료 시리즈)
DERIVED = {
    "kr_spread_aa_d": ("신용 스프레드 AA-", "level", diff, ("kr_corp_aa_d", "kr_rate3_d")),
    "kr_spread_bbb_d": ("신용 스프레드 BBB-", "level", diff, ("kr_corp_bbb_d", "kr_rate3_d")),
    "kr_fflow_d": ("외국인 주식 누적 순매수(시가총액 대비)", "sum", ratio, ("kr_fbuy_d", "kr_mcap_d")),
}
HORIZONS = [1, 2, 5, 10, 20]  # 사건 후 k번째 한국 영업일
WINDOW = ("발표일 D(미 동부 날짜)마다 변화 = D 다음 k번째 영업일 종가와 D 이하 마지막 영업일 종가의 차이"
          "(환율·주가지수는 100·ln 비율로 %, 금리·스프레드는 %p, 외국인 순매수는 차이가 아니라 윈도우 안 영업일 값의 합). 영업일은 그 시리즈에 관측이 있는 날이다. "
          "한국 종가(15:30 KST)는 같은 날짜 미 동부 01:30~02:30이라 D 종가는 발표 전, 다음 영업일 종가는 발표 후다.")
OUTCOME_LIMITS = [
    "결과변수마다 데이터가 시작되는 날이 달라 같은 사건 유형이어도 n이 다르다. 짧은 변수는 표본이 적어 구간이 넓다.",
    "결과변수 12개 × 시계 5개를 함께 보면 우연히 별(유의 표시)이 몇 개 붙는다. 조합 하나가 아니라 전체 모양을 읽는다.",
]
LIMITS = [
    "발표일에는 다른 뉴스(경제지표, 해외 시장 움직임)도 함께 나온다. 서프라이즈와 무관하면 치우치지는 않지만 잡음이 되어 구간을 넓힌다.",
    "윈도우가 며칠을 넘으면 다른 사건과 겹친다. k가 클수록(10·20영업일) 잡음이 커지고 구간이 넓어진다.",
    "D 종가 = 발표 전, 다음 영업일 종가 = 발표 후라는 규칙은 발표가 미 동부 02:30 이후일 때 성립한다. "
    "수집할 때마다 모든 발표 시각을 검사하고, 어긋나는 발표가 있으면 수집이 실패한다.",
    "표준오차는 이분산 강건(HC1)이고 구간은 정규 근사(±1·±1.645 SE)다. 부트스트랩이 아니다.",
] + OUTCOME_LIMITS

MIN_EVENTS = 30  # 주 표본 사건이 이보다 적으면 그 유형은 available false
# 유형: (이슈 category, 사건 계열(observation의 날짜별 시리즈, 값 = 크기), 방법, 윈도우 규칙, 표본 시작, 기본 이름)
TYPES = {
    "us_mp": ("us_mp", INSTRUMENT, "size", "next_day", "2000-01-01", "미국 통화정책(FOMC 서프라이즈)"),
    "eu_mp": ("eu_mp", "ev_eu_mp", "size", "next_day", "2000-01-01", "유럽 통화정책(ECB)"),
    "jp_mp": ("jp_mp", "ev_jp_mp", "size", "same_day", "2000-01-01", "일본 통화정책(일본은행)"),
    "kr_mp": ("kr_mp", "ev_kr_mp", "size", "same_day", "2000-01-01", "한국 통화정책(한국은행)"),
    "energy": ("energy", "ev_energy", "size", "next_day", "2000-01-01", "유가(OPEC 발표)"),
    "trade": ("trade", "ev_trade", "dummy", "next_day", "2017-01-01", "미국 관세 조치"),
    "geo": (None, "ev_geo", "daily", "same_day", "2000-01-01", "지정학 위험(일별)"),
}
# 충격 1단위(잠정, 이 표만 고치면 된다): (사건 계열 값에 곱할 배수, 뜻). us_mp의 배수는 spec의 shock_size / kappa.
SHOCKS = {
    "us_mp": (None, "발표 30분 윈도우에서 미국 2년물 금리를 %gbp 움직이는 FOMC 서프라이즈"),
    "eu_mp": (0.10, "ECB의 순수 통화정책 충격 +10bp(계열 +0.10)"),
    "jp_mp": (0.10, "일본은행 결정일 일본 10년 국채금리 +10bp(계열 +0.10)"),
    "kr_mp": (0.10, "한국은행 결정일 한국 단기 시장금리 +10bp(계열 +0.10)"),
    "energy": (10, "유가 선물을 10% 올리는 OPEC 발표(계열 +10)"),
    "trade": (1, "미국 관세 조치 1건(서명일)"),
    "geo": (1, "일별 지정학 위험 혁신 +1 표준편차"),
}
VARIANTS = {   # us_mp 비교 변형: id → (사건 계열, 환산 배수의 kappa, 이름, 설명). bs만 월간 모형의 us_mps_kappa를 쓴다
    "bs": ("us_mps_fomc", "us_mps_kappa", "이전 계열 (Bauer–Swanson 직교화 서프라이즈)",
           "발표 전 공개 정보로 예측되는 부분을 뺀 계열이다. 2023-12 발표까지만 있고, 환산 배수는 그 파일에서 잰 κ를 쓴다."),
    "pure": ("ev_us_mp_pure", KAPPA, "순수 통화정책 성분 (MP_median)",
             "서프라이즈 중 발표 윈도우에서 미국 주가가 금리와 반대로 움직인 부분이다. 미국 주가 반응으로 식별한 성분이라, "
             "미국 주가를 따라가는 KOSPI의 반응은 크게 나오기 쉽다. 주 결과와 같은 κ로 환산한다."),
    "info": ("ev_us_mp_info", KAPPA, "정보 효과 성분 (CBI_median)",
             "서프라이즈 중 미국 주가가 금리와 같은 방향으로 움직인 부분이다(연준이 경기를 좋게 본다는 신호로 읽힌 경우). "
             "주 결과와 같은 κ로 환산하므로 값은 '같은 크기의 서프라이즈가 모두 이 성분이었다면'이라는 뜻이고, "
             "이 성분의 실제 크기는 보통 서프라이즈의 절반쯤이다. 미국 주가 데이터가 없어 성분을 나눌 수 없는 발표는 두 성분에서 뺀다."),
}
HAC = "k영업일 윈도우가 날마다 겹쳐 표준오차는 HAC(Bartlett, k−1 시차, k = 1은 HC1)이고 구간은 정규 근사(±1·±1.645 SE)다."
TYPE_LIMITS = {
    "next_day": "D 종가(D가 휴일이면 그 전 영업일 종가)를 사건 전, 다음 영업일 종가를 사건 후로 본다(한국 장 마감 뒤 발표). "
                "한국 장중에 나온 사건이면 반응의 일부가 사건 전 값에 들어가 작게 나온다.",
    "same_day": "D 전 영업일 종가를 사건 전, D 종가(D가 휴일이면 다음 영업일 종가)를 사건 후로 본다(한국 장중 발표). "
                "사건 전 D 장중의 다른 움직임도 반응에 섞인다.",
    "size": ["사건별 변화를 상수와 사건 크기에 OLS 회귀한 기울기 × 1단위다. 같은 날의 다른 뉴스는 잡음이 되어 구간을 넓힌다.",
             "표준오차는 이분산 강건(HC1)이고 구간은 정규 근사(±1·±1.645 SE)다."],
    "dummy": ["크기 없이 사건일 여부만 쓴다: 사건일에 시작하는 k영업일 변화가 비사건일보다 평균적으로 얼마나 다른지다. "
              "조치의 크기·방향을 구분하지 않아 서로 반대인 반응이 상쇄될 수 있다.",
              "표본 시작일부터 마지막 사건일까지의 모든 영업일을 쓴다(그 후의 날을 비사건일로 세지 않으려고). "
              "같은 윈도우에 사건이 둘 이상이면 한 번만 센다.",
              "k > 1이면 사건 며칠 전 영업일의 윈도우도 사건 후 움직임을 담는데 이 날들은 비사건일로 센다: "
              "사건이 잦을수록, k가 길수록 반응이 0 쪽으로 작아진다.", HAC],
    "daily": ["사건을 고르지 않고 값이 있는 모든 날의 변화를 그날 값에 회귀한다. 지수는 뉴스의 양이지 정책의 크기가 아니다.",
              "주말·휴일 값은 같은 윈도우를 쓰는 영업일(same_day면 다음 영업일, next_day면 전 영업일)의 값과 평균해 "
              "영업일 하나로 센다. 회귀의 행과 n, HAC 시차는 결과 시리즈의 영업일 단위다.", HAC],
}
# 유형별 주의(limits 끝에 붙는다). {sd} = 주 표본 사건 크기의 표준편차, {ratio} = 1단위 / sd, {inv} = sd / 1단위,
# {last} = 사건 계열의 마지막 날짜.
NOTES = {
    "eu_mp": ["공개된 계열에는 2026년 회의가 아직 없다(마지막 사건 {last})."],
    "jp_mp": ["크기는 결정일 일본 10년 국채금리의 그날 변화이고 결과와 거의 같은 윈도우에서 잰다. 그날 금리를 움직인 정책 밖 "
              "뉴스도 들어 있어, 값은 식별된 통화정책 충격의 효과가 아니라 결정일에 함께 움직인 정도다."],
    "kr_mp": ["크기는 회의일 국고채 1년 금리의 그날 변화이고 결과와 같은 윈도우(전 영업일 종가 → 회의일 종가)에서 잰다. "
              "그날의 정책 밖 뉴스도 들어 있어, 값은 식별된 통화정책 충격의 효과가 아니라 회의일에 함께 움직인 정도다."],
    "energy": ["+10%는 이 계열 표준편차({sd:.2f}%)의 {ratio:.1f}배다. 보통 크기(1 표준편차)의 OPEC 서프라이즈라면 "
               "반응은 위 값의 약 {inv:.2f}배다."],
    "geo": ["반응은 잡음이 많은 일별 뉴스 지수가 1 표준편차 움직일 때의 값이라 작다."],
}
US_LIMITS = [
    "서프라이즈는 발표 전 공개 정보로 예측되는 부분을 빼지 않은 원 계열이다(이전에 쓰던 Bauer–Swanson 직교화 계열과 다른 점). "
    "이전 계열로 한 결과는 이슈 탭 유형별 과거 반응의 비교 표에 있다.",
    "공개된 계열의 마지막 발표는 {last}다. 그 뒤 발표는 계열이 갱신된 뒤에 들어간다.",
    "계열이 갱신되면 과거 값도 조금 바뀐다(주성분과 크기 조정을 전 기간으로 다시 계산한다). 바뀐 값은 새 수집 기준일로 추가된다.",
    "2년물 환산 배수 κ는 발표별 회귀 추정치이고 그 오차는 구간에 넣지 않았다.",
    "사건 목록은 원자료 그대로다. 정례 FOMC 성명 말고도 임시 발표와, 원자료가 사건으로 넣은 언론 보도 1건(2022-06-13)이 들어 있다.",
    "all 표본은 2008-07~2009-06 위기 구간을 넣는다. 2020-03~2020-12는 월간 모형과 같은 구간을 쓰려고 계속 뺀다.",
]


def load(con, when):
    """when 시점에 알 수 있던 {시리즈: {기간: 값}}: INSTRUMENT·KAPPA·OUTCOMES(없으면 예외; 파생은 원료에서 계산)와
    파생의 원료, DB에 있는 TYPES 사건 계열, 비교 계열(COMPARE)."""
    need = [s for s in OUTCOMES if s not in DERIVED] + [i for x in DERIVED.values() for i in x[3] if i not in OUTCOMES]
    raw = {s: asof(con, s, when) for s in dict.fromkeys([INSTRUMENT, KAPPA] + need)}
    for s, o in raw.items():
        if not o:
            how = "python -m kecho.eventdata" if s in (INSTRUMENT, KAPPA) else "python -m kecho.ingest"
            raise ValueError("%s: %s 기준 관측이 없다(%s를 돌려 수집한다)" % (s, when, how))
    for s, (_, _, f, ins) in DERIVED.items():
        raw[s] = f(*(raw[i] for i in ins))
    raw = {s: raw[s] for s in dict.fromkeys([INSTRUMENT, KAPPA] + OUTCOMES + need)}   # 표시 순서
    for s in [t[1] for t in TYPES.values()] + list(COMPARE):
        if s not in raw:
            o = asof(con, s, when)
            if o:
                raw[s] = o
    return raw


def latest(raw, sid=KAPPA):
    """raw[sid]({달: 기울기})의 가장 최근 달 값 = 환산 배수의 kappa. 없으면 None."""
    k = raw.get(sid)
    return k[max(k)] if k else None


def first_post(dates, day, rule="next_day"):
    """정렬된 관측일 dates에서 사건일 day의 post_1 위치. next_day는 day 다음, same_day는 day 포함 첫 관측."""
    return (bisect.bisect_right if rule == "next_day" else bisect.bisect_left)(dates, day)


def window(dates, day, k, rule="next_day"):
    """정렬된 관측일 dates에서 사건일 day의 (pre 위치, post_k 위치). 어느 끝이든 없으면 None."""
    # ponytail: 발표 시각은 여기서 보지 않는다. "D 종가 = 발표 전" 규칙은 eventdata의 파서가 수집 때 모든 발표가
    # 미 동부 02:30 이후인지 검사해 지킨다(어긋나면 수집 실패). 다른 경로로 들어온 us_mp 계열에는 이 검사가 없다.
    i = first_post(dates, day, rule)
    if i == 0 or i + k > len(dates):
        return None
    return i - 1, i + k - 1


def kind(s):
    """결과 시리즈 s의 변환(log·level·sum): 파생이면 DERIVED, 아니면 SERIES."""
    return DERIVED[s][1] if s in DERIVED else SERIES[s][2]


def changes(obs, transform, days, k, rule="next_day"):
    """사건일 days마다 k영업일 변화 (len(days),). 어느 끝이든 없으면 NaN. sum은 pre 다음 날부터 post_k까지 값의 합."""
    dates = sorted(obs)
    out = np.full(len(days), np.nan)
    for j, day in enumerate(days):
        w = window(dates, day, k, rule)
        if w is not None:
            a, b = obs[dates[w[0]]], obs[dates[w[1]]]
            out[j] = (100 * math.log(b / a) if transform == "log" else
                      sum(obs[d] for d in dates[w[0] + 1:w[1] + 1]) if transform == "sum" else b - a)
    return out


def regress(y, z, lags=0):
    """y를 상수와 z에 OLS. y가 NaN인 행은 뺀다. SE는 lags = 0이면 HC1, 아니면 HAC(Bartlett, lags 시차, 소표본
    보정 n/(n−2): lags = 0이면 HC1과 같다). 행 순서 = 시간 순서. → (기울기, SE, n, R²)."""
    ok = ~np.isnan(y)
    if ok.sum() < 3:
        raise ValueError("발표 %d개로는 회귀할 수 없다" % ok.sum())
    m = OLS(y[ok], np.column_stack([np.ones(ok.sum()), z[ok]]))
    r = m.fit(cov_type="HAC", cov_kwds={"maxlags": lags, "use_correction": True}) if lags else m.fit(cov_type="HC1")
    return r.params[1], r.bse[1], int(ok.sum()), r.rsquared


def select(ev, start, exclude):
    """사건 {날짜: 크기} 중 start 이후이고 exclude(달 [시작, 끝] 목록, 양끝 포함) 밖인 것, 날짜순."""
    return {d: x for d, x in sorted(ev.items()) if d >= start and not any(lo <= d[:7] <= hi for lo, hi in exclude)}


def events_of(ev, method):
    """사건 {날짜: 값}. dummy에서 값이 0인 날짜는 사건이 아니다(추가 전용 테이블에서 지운 사건). size·daily의 0은 관측치."""
    return {d: x for d, x in ev.items() if x != 0} if method == "dummy" else ev


REVIEWED = ("us_mp", "eu_mp", "jp_mp", "kr_mp", "trade")  # 검토 결과가 계산에 닿는 이슈 category(= 그 유형의 category)
NO_REVIEW = {"excluded": [], "added": [], "unmatched": []}


def review(con):
    """event 테이블(kecho.issues가 쓰는 이슈 목록)의 검토 결과 {category: {"approved": {날짜}, "rejected": {날짜}}}.
    날짜 = published(UTC ISO)의 UTC 날짜. auto는 읽지 않는다. 수집을 멈춘 출처(RETIRED)의 행은 읽지 않는다. 테이블이 없으면 {}."""
    # ponytail: 검토 상태는 vintage가 없어 build(con, when)의 과거 시점에도 지금 상태를 쓴다. 필요하면 상태 변경 이력 테이블.
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event'").fetchone():
        return {}
    out = {}
    for cat, day, status in con.execute("SELECT category, substr(published, 1, 10), status FROM event"
                                        " WHERE status IN ('approved', 'rejected') AND source NOT IN (%s) ORDER BY 1, 2, 3"
                                        % ",".join("?" * len(RETIRED)), sorted(RETIRED)):
        out.setdefault(cat, {"approved": set(), "rejected": set()})[status].add(day)
    return out


def apply(raw, rev):
    """검토 결과 rev(review)를 사건 계열에 반영한 raw 사본과 유형별 {"excluded", "added", "unmatched"}(정렬 목록).
    rejected 날짜가 그 유형의 사건일이면 main·all 모두에서 뺀다. approved 날짜가 사건일이 아니면 dummy는 사건(값 1)으로
    더하고, size는 크기가 없어 더하지 못하고 unmatched로만 알린다. 한 날짜에 승인과 기각이 함께 있으면 기각이 이긴다.
    REVIEWED 밖 category(energy, geo)는 영향이 없다."""
    raw, info = dict(raw), {}
    for t, (cat, sid, method, *_) in TYPES.items():
        r = rev.get(cat, {}) if cat in REVIEWED else {}
        rej, app = r.get("rejected", set()), r.get("approved", set())
        ev = set(events_of(raw.get(sid) or {}, method))
        new = sorted(app - ev - rej)
        info[t] = {"excluded": sorted(rej & ev), "added": new if method == "dummy" else [],
                   "unmatched": new if method == "size" else []}
        if info[t]["excluded"] or info[t]["added"]:
            raw[sid] = dict({d: x for d, x in (raw.get(sid) or {}).items() if d not in rej},
                            **dict.fromkeys(info[t]["added"], 1.0))
    return raw, info


def study(raw, exclude, c, series=INSTRUMENT, method="size", rule="next_day", start=""):
    """raw[series]의 start 이후, exclude 밖 사건으로 추정. c = 충격 1단위(계열 단위). → (표본 정보,
    {시리즈: {mean, se, lo68, hi68, lo90, hi90, n, r2}}). 리스트는 HORIZONS 순서, mean·se = 기울기·SE × c.
    dummy의 행 = 그 시리즈의 영업일(start ~ 마지막 사건일, exclude 밖), 지시변수 = 그날의 윈도우가 사건의 윈도우와 같다.
    daily의 행 = 사건 날짜가 rule로 놓이는 영업일(same_day: 그날 이상 첫 관측, next_day: 그날 이하 마지막 관측),
    크기 = 같은 영업일에 놓인 값들의 평균(주말·휴일 값이 영업일 윈도우를 중복하지 않게)."""
    src = events_of(raw[series], method)
    ev = select(src, start, exclude)
    days = list(ev)
    out = {}
    for s in OUTCOMES:
        if method == "dummy":
            dates, last = sorted(raw[s]), max(src)
            hit = {first_post(dates, d, rule) for d in days}
            rows = list(select({d: 0 for d in dates if d <= last}, start, exclude))
            z = np.array([first_post(dates, d, rule) in hit for d in rows], float)
        elif method == "daily":
            dates, groups = sorted(raw[s]), {}
            for d, x in ev.items():
                i = first_post(dates, d, rule) - (rule == "next_day")  # 그 윈도우의 영업일: same_day는 post_1, next_day는 pre
                if 0 <= i < len(dates):
                    groups.setdefault(dates[i], []).append(x)
            rows, z = list(groups), np.array([np.mean(v) for v in groups.values()])
        else:
            rows, z = days, np.array(list(ev.values()))
        fits = [regress(changes(raw[s], kind(s), rows, k, rule), z, 0 if method == "size" else k - 1)
                for k in HORIZONS]
        b, se, n, r2 = (np.array(x) for x in zip(*fits))
        m, e = b * c, se * abs(c)
        out[s] = {"mean": rnd(m), "se": rnd(e), "lo68": rnd(m - e), "hi68": rnd(m + e),
                  "lo90": rnd(m - 1.645 * e), "hi90": rnd(m + 1.645 * e), "n": n.tolist(), "r2": rnd(r2)}
    return {"start": days[0], "end": days[-1], "n": len(days), "exclude": exclude}, out


def short(irf):
    """event_study 블록 형식 {시리즈: {mean, se, n, r2}}."""
    return {o: {k: r[k] for k in ("mean", "se", "n", "r2")} for o, r in irf.items()}


def outcomes(raw):
    """결과변수 {id: {label, transform, unit, group, start(raw에서 그 시리즈의 첫 날짜), note}}, OUTCOMES 순서."""
    return {s: {"label": NAMES.get(s) or LABELS.get(s) or DERIVED[s][0], "transform": kind(s),
                "unit": "percentage points" if kind(s) == "level" else "percent",
                "group": META[s][0], "start": min(raw[s]), "note": META[s][1]} for s in OUTCOMES}


def groups():
    return {g: {"label": x[0], "note": x[1]} for g, x in GROUPS.items()}


def us_limits(raw):
    """us_mp 한계(event_study와 event_studies.types.us_mp가 같은 문장을 쓴다)."""
    return LIMITS + [x.format(last=max(raw[INSTRUMENT])) for x in US_LIMITS]


def block(raw, spec, kappa):
    """아티팩트 event_study 블록. 주 표본은 spec의 instrument_exclude, 비교는 with_crisis_exclude 밖 발표.
    kappa = ev_us_mp_kappa의 최근 값(latest(raw)). 월간 모형의 us_mps_kappa가 아니다. 경고는 블록 안에 따로 모은다
    (최상위 warnings는 월간 모형 것)."""
    # ponytail: SE는 HC1 + 정규 근사이고 kappa 추정 오차는 무시한다. 개선: 발표 단위 부트스트랩으로 kappa까지 다시 뽑기.
    c = spec["shock_size"] / kappa
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sample, irf = study(raw, spec["instrument_exclude"], c)
        sample_c, irf_c = study(raw, spec["with_crisis_exclude"], c)
    return {
        "method": "발표별 변화를 상수와 서프라이즈 %s에 OLS 회귀(HC1 표준오차). 반응 = 기울기 × shock_size / kappa" % INSTRUMENT,
        "instrument": INSTRUMENT,
        "window": WINDOW,
        "horizons": HORIZONS,
        "outcomes": outcomes(raw),
        "groups": groups(),
        "normalization": {"kappa": round(kappa, DIGITS), "shock_size": spec["shock_size"]},
        "sample": sample,                    # 주 표본: 쓴 발표의 처음·끝 날짜, 발표 수, 제외 구간
        "sample_with_crisis": sample_c,
        "limits": us_limits(raw),
        "warnings": sorted({"%s: %s" % (w.category.__name__, w.message) for w in caught}),
        "irf": short(irf),                   # {시리즈: {mean, se, n, r2}}, 리스트는 horizons 순서
        "irf_with_crisis": short(irf_c),
    }


def source(sid):
    """kecho.eventdata.SOURCES[sid] 중 화면에 쓰는 키(label, unit, citation, url, licence)만, 모듈이나 키가 없으면 {}.
    model.version이 이 값을 해시한다. 순환 import를 피하고 모듈이 없어도 되게 늦게 가져온다."""
    try:
        from kecho.eventdata import SOURCES
    except ImportError:
        return {}
    meta = SOURCES.get(sid)
    return {k: meta[k] for k in ("label", "unit", "citation", "url", "licence") if k in meta} if isinstance(meta, dict) else {}


def variants(raw, spec, reviewed):
    """us_mp 비교 변형 목록(VARIANTS 순서): 이전 Bauer–Swanson 계열과 JK 두 성분을 주 표본 규칙(제외 구간, 시작일, 윈도우)로
    추정한 main. 계열(이나 bs의 kappa)이 없거나 주 표본 사건이
    MIN_EVENTS 미만인 변형은 뺀다. 이슈 검토로 us_mp에서 뺀 날짜는 변형에서도 뺀다."""
    start, method, rule = TYPES["us_mp"][4], TYPES["us_mp"][2], TYPES["us_mp"][3]
    gone = set(reviewed["us_mp"]["excluded"]) if reviewed else set()
    out = []
    for vid, (sid, ksid, label, note) in VARIANTS.items():
        k = latest(raw, ksid)
        ev = {d: x for d, x in (raw.get(sid) or {}).items() if d not in gone}
        if not k or len(select(ev, start, spec["instrument_exclude"])) < MIN_EVENTS:
            continue
        sm, main = study(dict(raw, **{sid: ev}), spec["instrument_exclude"], spec["shock_size"] / k, sid, method, rule, start)
        out.append({"id": vid, "label": label, "note": note, "sample": {"start": sm["start"], "end": sm["end"]},
                    "n_events": sm["n"], "main": main})
    return out


SAME_DAY_NOTE = ("충격 크기를 결과와 같은 날에 잰다. 그래서 이 표는 사전 예측의 정확도가 아니라, "
                 "같은 날 함께 움직인 정도가 새 사건에서도 유지됐는지를 보여 준다.")
MIN_ARM = 15   # 기간별 안정성: 앞·뒤 기간 사건이 각각 이보다 적으면 그 조합은 None


def oos_predict(y, z, P, Q, rule):
    """사건 i의 예측 (ŷ, sd) (각 (N,), 평가하지 않는 사건은 NaN). 사건 순서 = 날짜순. P·Q = 사건 윈도우의 pre·post_k 날짜.
    학습 = 이전 사건 가운데 y가 있고 윈도우가 i의 pre 전에 끝난 것(next_day Q_j ≤ P_i, same_day Q_j < P_i), MIN_EVENTS개 이상."""
    # ponytail: 사건마다 닫힌 식 OLS를 다시 푼다(O(N²)). 사건이 수천 개로 늘면 누적합으로 바꾼다.
    yh, sd = np.full(len(y), np.nan), np.full(len(y), np.nan)
    has, P, Q = ~np.isnan(y), np.asarray(P), np.asarray(Q)
    for i in np.flatnonzero(has):
        tr = np.flatnonzero(has[:i] & ((Q[:i] <= P[i]) if rule == "next_day" else (Q[:i] < P[i])))
        m = len(tr)
        zt, yt = z[tr], y[tr]
        if m < MIN_EVENTS or np.ptp(zt) == 0:
            continue
        sxx = ((zt - zt.mean()) ** 2).sum()
        b = ((zt - zt.mean()) * (yt - yt.mean())).sum() / sxx
        a = yt.mean() - b * zt.mean()
        s2 = ((yt - a - b * zt) ** 2).sum() / (m - 2)
        yh[i] = a + b * z[i]
        sd[i] = math.sqrt(s2 * (1 + 1 / m + (z[i] - zt.mean()) ** 2 / sxx))
    return yh, sd


def oos_cell(y, z, P, Q, rule):
    """표본 외 검증 한 조합 {n, ratio, cw, sign, cover68, cover90}(반올림). 평가 사건이 MIN_EVENTS 미만이면 None.
    ratio = 무변화 예측 대비 RMSE 비율, cw = Clark–West t(단측), sign = 부호 적중 비율."""
    # ponytail: CW에 HAC를 쓰지 않는다(사건 윈도우가 서로 거의 겹치지 않는다). 윈도우가 겹치는 데이터면 HAC로 바꾼다.
    yh, sd = oos_predict(y, z, P, Q, rule)
    ev = ~np.isnan(yh)
    n = int(ev.sum())
    if n < MIN_EVENTS:
        return None
    y, yh, sd = y[ev], yh[ev], sd[ev]
    f = 2 * y * yh   # = y² − ((y − ŷ)² − ŷ²)
    both = (y != 0) & (yh != 0)
    err = np.abs(y - yh)
    return {"n": n,
            "ratio": math.sqrt(((y - yh) ** 2).mean() / (y ** 2).mean()) if (y ** 2).sum() else None,
            "cw": f.mean() / (f.std(ddof=1) / math.sqrt(n)) if f.std(ddof=1) else None,
            "sign": (np.sign(y[both]) == np.sign(yh[both])).mean() if both.any() else None,
            "cover68": (err <= sd).mean(), "cover90": (err <= 1.645 * sd).mean()}


def stab_cell(y, z, late, c):
    """기간별 안정성 한 조합 {n_before, n_after, before, after, diff, se}(반올림). y = a + b·z + a2·D + b2·z·D의 HC1.
    앞·뒤 기간 사건이 MIN_ARM개 미만이면 None. c = 충격 1단위."""
    ok = ~np.isnan(y)
    n1, n0 = int((ok & late).sum()), int((ok & ~late).sum())
    if min(n0, n1) < MIN_ARM:
        return None
    d = late[ok].astype(float)
    r = OLS(y[ok], np.column_stack([np.ones(ok.sum()), z[ok], d, z[ok] * d])).fit(cov_type="HC1")
    b, b2 = r.params[1], r.params[3]
    return {"n_before": n0, "n_after": n1, "before": b * c, "after": (b + b2) * c, "diff": b2 * c, "se": r.bse[3] * abs(c)}


def checks(raw, ev, rule, c, split):
    """사건 {날짜: 크기} ev(주 표본, 날짜순)의 표본 외 검증 조합(oos의 cells)과 기간별 안정성 조합(stability의 cells).
    cells = {결과변수: {지표: HORIZONS 순서 리스트(계산할 수 없으면 None)}}, 값은 DIGITS로 반올림."""
    days, z = list(ev), np.array(list(ev.values()))
    late = np.array([d[:7] >= split for d in days])
    oos, stab = {}, {}
    for s in OUTCOMES:
        dates, a, b = sorted(raw[s]), [], []
        for k in HORIZONS:
            y = changes(raw[s], kind(s), days, k, rule)
            w = [window(dates, d, k, rule) for d in days]
            P, Q = [dates[x[0]] if x else "" for x in w], [dates[x[1]] if x else "" for x in w]
            a.append(oos_cell(y, z, P, Q, rule))
            b.append(stab_cell(y, z, late, c))
        oos[s], stab[s] = ({m: [None if x is None or x[m] is None else
                                (x[m] if m.startswith("n") else round(float(x[m]), DIGITS)) for x in cells]
                            for m in keys} for cells, keys in ((a, ("n", "ratio", "cw", "sign", "cover68", "cover90")),
                                                               (b, ("n_before", "n_after", "before", "after", "diff", "se"))))
    return oos, stab


def studies(raw, spec, kappa, reviewed=None):
    """아티팩트 event_studies 블록: 유형마다 main(spec의 instrument_exclude 밖)과 all(제외 없음; us_mp만
    with_crisis_exclude 밖, event_study와 같은 숫자). 사건 계열이 없거나 주 표본 사건이 MIN_EVENTS 미만이면
    available false와 이유(빌드는 계속). raw는 apply를 거친 것, reviewed = apply의 유형별 검토 반영(없으면 빈 목록).
    kappa = us_mp의 환산 배수(block과 같은 값). 사용 가능한 us_mp에는 비교 변형 variants가 붙는다."""
    types = {}
    for t, (cat, sid, method, rule, start, name) in TYPES.items():
        size, unit = SHOCKS[t]
        meta = source(sid)
        if t == "us_mp":
            unit %= spec["shock_size"] * 100
        if meta.get("unit"):
            unit += " (원자료 단위: %s)" % meta["unit"]
        e = {"available": True, "label": meta.get("label") or name, "category": cat, "unit": unit,
             "method": method, "rule": rule,
             "source": {k: meta.get(k) for k in ("citation", "url", "licence")} if meta else None,
             "review": (reviewed or {}).get(t, NO_REVIEW)}
        ev = events_of(raw.get(sid) or {}, method)
        n = len(select(ev, start, spec["instrument_exclude"]))
        reason = ("사건 계열 %s이(가) DB에 없다(아직 수집 전)" % sid if not ev else
                  "사건 계열 %s의 기간이 YYYY-MM-DD 형식이 아니다" % sid if any(len(d) != 10 for d in ev) else
                  "주 표본 사건이 %d개다(%d개 미만)" % (n, MIN_EVENTS) if n < MIN_EVENTS else None)
        if reason:
            types[t] = dict(e, available=False, reason=reason)
            continue
        ex = spec["instrument_exclude"]
        c = spec["shock_size"] / kappa if size is None else size
        (sm, main), (sa, every) = (study(raw, x, c, sid, method, rule, start)
                                   for x in (ex, spec["with_crisis_exclude"] if t == "us_mp" else []))
        notes = []
        if t in NOTES:
            sd = np.std(list(select(ev, start, ex).values()), ddof=1)
            notes = [x.format(sd=sd, ratio=c / sd, inv=sd / c, last=max(ev)) for x in NOTES[t]]
        types[t] = dict(e, sample={"start": sm["start"], "end": sm["end"]}, exclude=ex,
                        n_events={"main": sm["n"], "all": sa["n"]}, main=main, all=every,
                        limits=us_limits(raw) if t == "us_mp"
                        else [TYPE_LIMITS[rule]] + TYPE_LIMITS[method] + OUTCOME_LIMITS + notes)
        if method == "size":   # 주 표본 사건으로 표본 외 검증과 기간별 안정성
            oos, stab = checks(raw, select(ev, start, ex), rule, c, spec["split"])
            types[t]["oos"] = {"min_train": MIN_EVENTS, "note": SAME_DAY_NOTE if rule == "same_day" else None, "cells": oos}
            types[t]["stability"] = {"cut": spec["split"], "cells": stab}
        if t == "us_mp":
            types[t]["variants"] = variants(raw, spec, reviewed)
    return {"horizons": HORIZONS,
            "groups": groups(),
            "outcomes": {s: {k: x[k] for k in ("label", "unit", "group", "start", "note")} for s, x in outcomes(raw).items()},
            "types": types}
