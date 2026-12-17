"""시리즈 카탈로그: id -> (출처, 코드, 변환). ECOS 코드는 '통계표/주기/항목1[/항목2]'(주기 M 월·D 일·Q 분기).
FRED 코드는 'ID[/주기]': 주기가 없으면 월간(기간 'YYYY-MM'), '/D'면 일별(기간 'YYYY-MM-DD', 2000-01-01부터).
frbsf 코드는 '시트/열'(Year·Month 열이 있는 시트면 월별 값, Date 열이 있는 발표 단위 시트면 발표일별 값)
또는 '시트/y열~x열'(발표 단위로 y를 상수와 x에 회귀한 기울기 1개).

변환: 'log' = 저장값 → 100·ln, 'level' = 그대로(%).
us_mps·us_mps_kappa는 패널·VAR 변수가 아니라 us_rate 충격의 식별 도구와 정규화 상수(model.py)다.
*_d(일별, 기간 'YYYY-MM-DD')와 us_mps_fomc(발표일 'YYYY-MM-DD')는 월간 모델에 들어가지 않는다:
*_d는 일별 사건 연구(events.py, OUTCOMES에 든 것과 그 파생(스프레드·외국인 순매수 비율)의 원료만)와 대시보드 머리글의 최신 일별 값에 쓴다. us_mps_fomc는 일별 사건 연구의
주 서프라이즈(ev_us_mp, eventdata.py)가 아니라 이전 Bauer–Swanson 계열과의 비교용(variants)이다.
kr_impp·kr_impp_oil·kr_tot·kr_loan_*는 월간 국소투영(lp.py)의 결과변수로만 쓰는 월간 시리즈다(VAR 패널 밖).
kr_ccsi·kr_bsi·kr_exp·kr_fxres·kr_emp·kr_unemp도 월간 국소투영의 경제주체 지표(AGENTS)이자 지표 탭(INDICATORS)의 시리즈다(VAR 패널 밖).
주기 Q(분기, 기간 'YYYY-Qn')의 kr_gdp는 지표 탭에만 쓴다(VAR 패널·월간 국소투영 밖).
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
    "kr_impp": ("ecos", "401Y015/M/*AA/W", "log"),
    "kr_impp_oil": ("ecos", "401Y015/M/201121AA/C", "log"),
    "kr_tot": ("ecos", "403Y005/M/A", "log"),
    "kr_loan_hh": ("ecos", "121Y006/M/BECBLA03", "level"),
    "kr_loan_firm": ("ecos", "121Y006/M/BECBLA02", "level"),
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
    "kr_ccsi": ("ecos", "511Y002/M/FME/99988", "level"),
    "kr_bsi": ("ecos", "512Y013/M/99988/AA", "level"),
    "kr_exp": ("ecos", "901Y118/M/T002", "log"),
    "kr_fxres": ("ecos", "732Y001/M/99", "log"),
    "kr_emp": ("ecos", "901Y027/M/I61E/I28A", "level"),
    "kr_unemp": ("ecos", "901Y027/M/I61BC/I28A", "level"),
    "kr_gdp": ("ecos", "200Y104/Q/1400", "log"),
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
    "kr_impp": "수입물가(원화 기준)",
    "kr_impp_oil": "원유 수입물가(계약통화 기준)",
    "kr_tot": "순상품교역조건",
    "kr_loan_hh": "가계대출 금리",
    "kr_loan_firm": "기업대출 금리",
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
    "kr_ccsi": "소비자심리지수",
    "kr_bsi": "기업경기실사지수(전산업 업황 실적)",
    "kr_exp": "수출액(통관)",
    "kr_fxres": "외환보유액",
    "kr_emp": "고용률",
    "kr_unemp": "실업률",
    "kr_gdp": "실질 GDP(계절조정)",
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
    "kr_impp": "지수",
    "kr_impp_oil": "지수",
    "kr_tot": "지수",
    "kr_loan_hh": "%",
    "kr_loan_firm": "%",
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
    "kr_ccsi": "지수",
    "kr_bsi": "지수",
    "kr_exp": "천달러",
    "kr_fxres": "천달러",
    "kr_emp": "%",
    "kr_unemp": "%",
    "kr_gdp": "십억원",
}

INDICATORS = {   # 분류 → 대표 지표(화면 순서). 분류 키와 설명은 events.GROUPS
    "market": ["kr_fx_d", "kr_rate3_d", "kr_kospi_d"],
    "household": ["kr_ccsi", "kr_loan_hh", "kr_cons"],
    "firm": ["kr_bsi", "kr_exp", "kr_spread_aa_d"],     # 스프레드는 저장하지 않는 파생(events.DERIVED)
    "government": ["kr_base_d", "kr_fxres"],
    "people": ["kr_cpi", "kr_emp", "kr_unemp", "kr_gdp"],
}
RELEASE = {      # id → 공표 시점 문구. 2026년 하반기 공식 공표일에서 읽었다(analysis/05 문서 4절). 없으면 API는 null
    "kr_fx_d": "매 영업일", "kr_rate3_d": "매 영업일", "kr_kospi_d": "매 영업일", "kr_spread_aa_d": "매 영업일",
    "kr_ccsi": "그 달 하순", "kr_loan_hh": "다음 달 말",
    "kr_cons": "다음 달 말(보도 기준, 공식 일정 미확인)",
    "kr_bsi": "그 달 하순",
    "kr_exp": "다음 달 1일(잠정치)",   # ECOS에는 그보다 늦게 들어온다
    "kr_base_d": "결정 회의 당일", "kr_fxres": "다음 달 초",
    "kr_cpi": "다음 달 초", "kr_emp": "다음 달 중순", "kr_unemp": "다음 달 중순",
    "kr_gdp": "분기 뒤 약 4주(속보치)",
}
