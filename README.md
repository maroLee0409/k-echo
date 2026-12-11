# K-Echo (구 K-EDT)

세계에서 일이 생겼을 때 한국의 가계·기업·정부·국가 간 거래에 어떤 영향이 오는지를 과거 자료로 추정하는 프로젝트다. LLM은 쓰지 않는다. 숫자는 모두 시장 가격과 공개 계열에서 나온다.

이름은 과거 사건이 지금 다시 울린다(Echo)는 뜻이다. 2026-12-11에 K-EDT에서 K-Echo로 바꿨다. 그 전에 만든 분석 그림의 출처 줄과 산출물 id에는 옛 이름으로 만든 결과가 그대로 남아 있다.

## 분석 기록

분석은 단계마다 `analysis/` 아래에 문서, 그림, 그림을 만드는 스크립트를 함께 쌓는다.

| 단계 | 질문 | 핵심 결과 |
|---|---|---|
| [01 미국 통화정책 서프라이즈](analysis/01_us_mp_shock/README.md) | 연준 발표가 시장 예상과 다르면 다음 날 한국의 환율·금리·주가는 얼마나 움직이나 | 미국 2년물 +25bp 서프라이즈당 원/달러 +1.40%, 국고채 3년 +0.124%p, KOSPI −3.22% (발표 208건, 2000 ~ 2026) |
| [02 주체별 결과 변수](analysis/02_agent_outcomes/README.md) | 같은 충격이 가계·기업·정부·국가 간 지표를 각각 얼마나 움직이나 | 결과 변수 4개 → 12개. 회사채 금리는 국고채만큼 오르고(+0.107%p) 신용 스프레드와 외국인 주식 순매수는 0과 구별되지 않는다. CD 금리는 첫날 +0.024%p로 늦게 따라온다 |
| [03 월간 국지투영 시범](analysis/03_monthly_lp/README.md) | 한 달에 한 번 나오는 지표(물가, 대출 금리)에서도 충격의 영향을 가려낼 수 있나 | 유가 선물 +10% 충격 한 달 뒤 수입물가 +3.70%, 소비자물가 +0.43%로 방향과 순서는 일관되지만, 칸 수를 감안한 기준을 넘는 칸은 없다. 미국 통화정책 → 국고채·대출 금리·신용 스프레드는 20칸 모두 0과 구별되지 않는다. 그래서 월간 분석은 넓히지 않는다 |
| [04 검증 장치와 기준 전망](analysis/04_validation/README.md) | 과거 평균 반응을 새 사건에 쓰면 아무 예측도 하지 않는 것보다 나은가. 충격이 없을 때의 기준 전망은 믿을 만한가 | 미리 한 예측이 통한 유형은 미국 통화정책뿐이다(60칸 중 21칸. 발표 다음 날 국고채 3년·환율·KOSPI의 예측 오차는 2.4 ~ 5.7% 준다). 방향을 맞히는 비율의 칸 중앙값은 50 ~ 55%다(미국 통화정책 다음 날 칸은 57 ~ 65%). 기준 전망은 BVAR로 바꿨고 무변화 대비 오차는 0.97배다(기존 VAR 1.07배). 물가는 낫고 금리·환율은 무변화를 못 이긴다 |

### 01에서 본 것

모형은 일별 사건 연구다. 연준 발표 30분 창에서 금리 선물이 움직인 크기(서프라이즈)에, 발표 뒤 한국 시장의 변화를 회귀한다.

![창 길이별 반응](analysis/01_us_mp_shock/figures/06_horizons.png)

![사건 유형별 t값](analysis/01_us_mp_shock/figures/10_types_tstat.png)

자료, 모형, 검증, 한계와 나머지 그림 8장은 [분석 01 문서](analysis/01_us_mp_shock/README.md)에 있다.

### 02에서 본 것

같은 모형에서 결과 변수를 주체별 일별 지표 12개로 넓혔다. 아래는 미국 통화정책 서프라이즈에 대한 반응의 t통계량이다(창 길이 1 ~ 20영업일).

![주체별 결과 변수의 t통계량](analysis/02_agent_outcomes/figures/01_agent_overview.png)

주체별 결과, 표본을 맞춘 비교, 다른 사건 유형과 나머지 그림 9장은 [분석 02 문서](analysis/02_agent_outcomes/README.md)에 있다.

### 03에서 본 것

월간 지표로 넘어갈 수 있는지를 두 쌍으로 시험했다. 모형은 월간 국지투영이고, 칸마다 이 표본으로 가려낼 수 있는 가장 작은 반응(탐지 한계)을 같이 싣는다. 아래는 충격 뒤 0 ~ 12개월 누적 반응의 t통계량이다.

![월간 반응의 t값](analysis/03_monthly_lp/figures/01_overview.png)

탐지 한계, 사전 추세, 사건 달 하나씩 빼기, 순열 위약과 나머지 그림 9장은 [분석 03 문서](analysis/03_monthly_lp/README.md)에 있다.

### 04에서 본 것

앞선 사건만으로 추정한 평균 반응을 그다음 사건에 적용해, 아무 예측도 하지 않는 것(무변화)과 표본 밖에서 견줬다. 충격이 없을 때의 월간 기준 전망은 VAR에서 BVAR로 바꾸고 무변화·AR·VAR와 같은 방식으로 비교했다. 아래는 기준 전망의 오차 비율, 사건 유형별로 표본 밖 기준을 넘은 칸 수, 앞뒤 기간의 반응 차이가 개별 기준을 넘은 칸 수다.

![4단계 결과 한눈에](analysis/04_validation/figures/01_overview.png)

변수별 전망 오차, 조임 세기와 전망 구간 적중률, 유형별 표본 밖 결과, 기간별 안정성과 나머지 그림 9장은 [분석 04 문서](analysis/04_validation/README.md)에 있다.

## 구성

- `backend/kecho/`: 자료 수집(`ingest`, `eventdata`, `issues`), 모형(`events` 일별 사건 연구와 표본 밖 검증, `bvar`·`model` 월간 기준 전망, `validate` 전망 평가, `lp` 월간 국지투영), API(`api`, FastAPI + SQLite)
- `frontend/`: 화면(React + TypeScript + ECharts). 이슈, 일정, 시나리오, 검증 탭
- `analysis/`: 단계별 분석 기록
- `DESIGN.md`: 처음 설계. 지도, LLM 예측, 뉴스 수집은 그 뒤에 뺐으므로 지금 코드와 다른 곳이 있다

## 실행

의존성은 `backend/pyproject.toml`(Python 3.12)과 `frontend/package.json`에 있다. 원자료와 DB(`data/`)는 저장소에 없고 각자 수집한다. 한국은행 ECOS 키는 환경변수 `ECOS_API_KEY`로만 준다.

```bash
# 자료 수집과 모형 만들기 (backend/ 에서)
.venv/bin/python -B -m kecho.ingest
.venv/bin/python -B -m kecho.eventdata
.venv/bin/python -B -m kecho.model
```

```bash
# API (backend/ 에서)
.venv/bin/uvicorn kecho.api:app --port 8000
```

```bash
# 화면 (저장소 루트에서)
npm --prefix frontend run dev
```

## 확인

```bash
# 백엔드: backend/ 에서 테스트 파일을 하나씩 돌린다
for f in tests/test_*.py; do KECHO_REFRESH_MIN=0 .venv/bin/python -B $f || echo "실패: $f"; done
```

```bash
# 프런트
npm --prefix frontend test && npm --prefix frontend run build
```
