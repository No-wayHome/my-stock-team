# my-stock-team

한국 주식 리서치를 위한 **Claude Code 플러그인**입니다. 종목명을 입력하면 관점별 애널리스트가 협업해 리서치를 만들고, 디자인된 **PPTX 리포트**로 내보냅니다. 성장·모멘텀 중심, 단기(~6개월) 시계.

## 구성

```
my-stock-team/
├── .claude-plugin/
│   ├── plugin.json          # 플러그인 매니페스트 (name: my-stock-team, v1.0.0)
│   └── marketplace.json     # 설치 카탈로그
├── agents/                  # 서브에이전트 5종
│   ├── fundamental-analyst-dart.md     # 재무·실적·공시 (DART)
│   ├── market-technical-analyst.md     # 차트·추세·거래량 (FinanceDataReader)
│   ├── news-sentiment-analyst.md       # 뉴스·공시 이슈·시장 심리 (웹서치)
│   ├── risk-manager-analyst.md         # 하방 위험·유동성 (pykrx)
│   └── report-quality-validator.md     # 최종 품질 감사 (통과/보류)
├── skills/
│   └── report-pptx/         # 리서치(.md) → 디자인 PPTX 변환 스킬
└── commands/
    └── analyze-stock.md     # /analyze-stock — 분석 워크플로 커맨드
```

## 사용법

1. **커맨드로 한 번에**: `/analyze-stock 삼성전자`
   → 4관점 병렬 분석 → 리스크 종합 → 리드 종합 → 품질 검증 → `reports/삼성전자.pptx` 생성.
2. **개별 호출**: 각 애널리스트는 Agent 도구로, 리포트 변환은 `report-pptx` 스킬로 따로 쓸 수 있습니다.

## 사전 준비 (설치자가 직접)

- **DART API 키** — `fundamental-analyst-dart` 는 프로젝트 루트 `.env` 의 `DART_KEY` 환경변수를 읽습니다. 키는 [OpenDART](https://opendart.fss.or.kr/)에서 발급받아 본인 환경에 설정하세요. **이 플러그인에는 어떤 비밀값도 포함돼 있지 않습니다.**
- **파이썬 패키지** — 분석·리포트에 다음을 사용합니다: `opendartreader`, `FinanceDataReader`, `pykrx`, `python-pptx`.
  ```
  pip install opendartreader FinanceDataReader pykrx python-pptx python-dotenv
  ```

## 설치 (플러그인 마켓플레이스)

이 폴더(또는 이를 담은 git 저장소)를 마켓플레이스로 추가한 뒤 설치합니다.
```
/plugin marketplace add <이 저장소 경로 또는 URL>
/plugin install my-stock-team@my-stock-team
```

## 가드레일

- 모든 수치에 `(출처: 데이터명, 연도/날짜)` 표기 — 출처 없는 수치 금지.
- 데이터 없으면 "확인 불가", 출처 불명 뉴스는 "미확인".
- 매수·매도·보유·목표가·비중 단정 금지 — 의사결정 지원까지만, 최종 판단은 사람.
- 리포트 첫머리 "무료 공개 데이터 기반 학습용" 고지, 끝에 데이터 출처·기준일 목록.

> 본 플러그인의 산출물은 학습용 참고 자료이며 투자 권유가 아닙니다.
