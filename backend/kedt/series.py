"""시리즈 카탈로그: id -> (출처, 코드, 변환). ECOS 코드는 '통계표/주기/항목1[/항목2]'.
FRED 코드는 'ID[/주기]': 주기가 없으면 월간(기간 'YYYY-MM'), '/D'면 일별(기간 'YYYY-MM-DD', 2000-01-01부터).
frbsf 코드는 '시트/열'(Year·Month 열이 있는 시트면 월별 값, Date 열이 있는 발표 단위 시트면 발표일별 값)
또는 '시트/y열~x열'(발표 단위로 y를 상수와 x에 회귀한 기울기 1개).

변환: 'log' = 저장값 → 100·ln, 'level' = 그대로(%).
us_mps·us_mps_kappa는 패널·VAR 변수가 아니라 us_rate 충격의 식별 도구와 정규화 상수(model.py)다.
*_d(일별, 기간 'YYYY-MM-DD')와 us_mps_fomc(발표일 'YYYY-MM-DD')는 월간 모델에 들어가지 않는다:
*_d는 일별 사건 연구(events.py, OUTCOMES에 든 것과 그 파생(스프레드·외국인 순매수 비율)의 원료만)와 대시보드 머리글의 최신 일별 값에 쓴다. us_mps_fomc는 일별 사건 연구의
주 서프라이즈(ev_us_mp, eventdata.py)가 아니라 이전 Bauer–Swanson 계열과의 비교용(variants)이다.
"""

SERIES = {
    "us_ip": ("fred", "INDPRO", "log"),
    "us_cpi": ("fred", "CPIAUCSL", "log"),
    "us_rate": ("fred", "GS2", "level"),
    "us_ffr": ("fred", "FEDFUNDS", "level"),
    "us_mps": ("frbsf", "Monthly (update 2023)/MPS_ORTH", "level"),
    "us_mps_kappa": ("frbsf", "FOMC (update 2023)/TNOTE02~MPS_ORTH", "level"),
    "kr_fx": ("ecos", "731Y004/M/0000001/0000100", "log"),
    "kr_rate": ("ecos", "721Y001/M/5020000", "level"),
    "kr_base": ("ecos", "722Y001/M/0101000", "level"),
    "kr_cpi": ("ecos", "901Y009/M/0", "log"),
    "kr_cons": ("ecos", "901Y100/M/G0/T3", "log"),
    "kr_inv": ("ecos", "901Y066/M/I15B", "log"),
    "kr_fx_d": ("ecos", "731Y003/D/0000003", "log"),
    "kr_rate3_d": ("ecos", "817Y002/D/010200000", "level"),
    "kr_rate10_d": ("ecos", "817Y002/D/010210000", "level"),
    "kr_kospi_d": ("ecos", "802Y001/D/0001000", "log"),
    "kr_cd_d": ("ecos", "817Y002/D/010502000", "level"),
    "kr_corp_aa_d": ("ecos", "817Y002/D/010300000", "level"),
    "kr_corp_bbb_d": ("ecos", "817Y002/D/010320000", "level"),
    "kr_kosdaq_d": ("ecos", "802Y001/D/0089000", "log"),
    "kr_fx_jpy_d": ("ecos", "731Y003/D/0000006", "log"),
    "kr_fx_cny_d": ("ecos", "731Y003/D/0000010", "log"),
    "kr_fbuy_d": ("ecos", "802Y001/D/0030000", "level"),
    "kr_mcap_d": ("ecos", "802Y001/D/0183000", "level"),
    "us_mps_fomc": ("frbsf", "FOMC (update 2023)/MPS_ORTH", "level"),
    "us_ffr_d": ("fred", "DFF/D", "level"),
    "us_rate_d": ("fred", "DGS2/D", "level"),
    "kr_base_d": ("ecos", "722Y001/D/0101000", "level"),
}

# 화면 표시 이름
LABELS = {
    "us_ip": "미국 산업생산",
    "us_cpi": "미국 소비자물가",
    "us_rate": "미국 국채 2년 금리",
    "us_ffr": "미국 연방기금금리",
    "us_mps": "FOMC 서프라이즈",
    "us_mps_kappa": "서프라이즈 정규화 상수",
    "kr_fx": "원·달러 환율",
    "kr_rate": "국고채 3년 금리",
    "kr_base": "한국은행 기준금리",
    "kr_cpi": "소비자물가",
    "kr_cons": "소매판매",
    "kr_inv": "설비투자",
    "kr_fx_d": "원·달러 환율 종가",
    "kr_rate3_d": "국고채 3년 금리 일별",
    "kr_rate10_d": "국고채 10년 금리 일별",
    "kr_kospi_d": "KOSPI",
    "kr_cd_d": "CD 91일 금리",
    "kr_corp_aa_d": "회사채 AA- 3년 금리",
    "kr_corp_bbb_d": "회사채 BBB- 3년 금리",
    "kr_kosdaq_d": "KOSDAQ",
    "kr_fx_jpy_d": "원/100엔 환율",
    "kr_fx_cny_d": "원/위안 환율",
    "kr_fbuy_d": "외국인 순매수(유가증권시장)",
    "kr_mcap_d": "시가총액(유가증권시장)",
    "us_mps_fomc": "FOMC 서프라이즈(발표별)",
    "us_ffr_d": "미국 연방기금 실효금리",
    "us_rate_d": "미국 국채 2년 금리(일별)",
    "kr_base_d": "한국은행 기준금리(일별)",
}

# 저장된 원자료 값의 단위(변환 전). us_mps = 금리 선물 변화(%p) 기준 서프라이즈, kappa = 2년물 %p / 서프라이즈 1단위
UNITS = {
    "us_ip": "지수",
    "us_cpi": "지수",
    "us_rate": "%",
    "us_ffr": "%",
    "us_mps": "%p",
    "us_mps_kappa": "배",
    "kr_fx": "원",
    "kr_rate": "%",
    "kr_base": "%",
    "kr_cpi": "지수",
    "kr_cons": "지수",
    "kr_inv": "지수",
    "kr_fx_d": "원",
    "kr_rate3_d": "%",
    "kr_rate10_d": "%",
    "kr_kospi_d": "지수",
    "kr_cd_d": "%",
    "kr_corp_aa_d": "%",
    "kr_corp_bbb_d": "%",
    "kr_kosdaq_d": "지수",
    "kr_fx_jpy_d": "원",
    "kr_fx_cny_d": "원",
    "kr_fbuy_d": "억원",
    "kr_mcap_d": "억원",
    "us_mps_fomc": "%p",
    "us_ffr_d": "%",
    "us_rate_d": "%",
    "kr_base_d": "%",
}
