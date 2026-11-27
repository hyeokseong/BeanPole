# BeanPole

Autodesk Maya 용 **자동차 리깅 자동화 툴**입니다. 차체(Root)와 바퀴(Wheel) 모델을 등록하면 조인트와 컨트롤러를 만들어 주고, USD 모델링을 불러와 메쉬 / USD 모드를 버튼 하나로 전환할 수 있습니다.

- 현재 버전: **3.07**
- 주 사용 환경: **Maya 2022** (Python 2.7 모드, Python 3 모드에서도 동작하도록 작성)
- USD 기능: Maya USD 플러그인(`pxrUsd` / `mayaUsdPlugin`) 필요

## 주요 기능

| 기능 | 설명 |
|---|---|
| 리그 자동 빌드 | Root / Wheel 등록 후 조인트·컨트롤러 생성, Bank / Suspension / Handle 옵션 선택, Auto Build |
| USD 불러오기 | 상위 USD 경로와 버전을 지정해 high / low 모델을 메쉬 또는 USD(Assembly) 모드로 불러오기 |
| Constraint | 조인트 + 그룹(부품)을 선택해 parent / scale constraint 연결 (low 모델 자동 연결) |
| 모드 · 버전 전환 | 컨트롤러와 조인트는 유지한 채 모델링만 메쉬 ↔ USD, 또는 다른 버전으로 교체. 기록된 constraint 를 포즈와 무관하게 다시 연결 |

## 설치와 실행

`beanPole/` 폴더 자체를 Maya 스크립트 경로(`sys.path`)에 추가한 뒤 모듈 이름으로 임포트합니다.

```python
import sys
sys.path.append('/path/to/beanPole')   # beanPole 폴더 경로

import buildBeanPole
buildBeanPole.openUI()
```

`beanPole.buildBeanPole` 같은 패키지 경로로는 임포트하지 않습니다. (`buildBeanPole.py` 가 같은 폴더의 동반 파일을 모듈 이름으로 읽습니다.)

동반 파일은 모두 `buildBeanPole.py` 와 같은 폴더에 있어야 합니다.

| 파일 | 역할 | 없을 때 |
|---|---|---|
| `buildBeanPole.py` | 코어 로직 + 메인 윈도우 | - |
| `buildBeanPoleUI.py` | UI 위젯 / 레이아웃 | UI 생성 불가 (필수) |
| `buildBeanPoleStyle.qss` | UI 스타일 | 스타일 없이 Maya 기본 룩 |
| `buildBeanPoleData.json` | 컨트롤러 커브 좌표 | 컨트롤러 생성 불가 (필수) |
| `buildBeanPoleUsd.py` | USD 불러오기 / 전환 | USD 기능만 비활성 (선택) |

## 사용 방법

화면은 작업 순서대로 위에서 아래로 놓여 있습니다.

1. **모델 불러오기**
   - 상위 USD 경로(예: `/show/.../asset/carC/model/model.usd`)를 입력하면 버전 목록이 채워집니다. 기본은 최신 버전입니다.
   - `메쉬` / `USD` 중 모드를 고르고 `불러오기`를 누릅니다. 불러온 뒤에는 이 버튼이 잠깁니다.
2. **리그 빌드**
   - Root / Wheel 모델을 선택하고 `+` 로 등록한 뒤 `Build` 를 누르거나, `Auto Build` 로 한 번에 만듭니다.
   - Bank / Suspension / Handle 은 글자 옆 동그라미로 포함 여부를 정합니다.
3. **연결 / 전환**
   - 조인트 1개와 연결할 그룹(부품)을 선택하고 `Constraint` 를 누릅니다.
   - 오른쪽 전환 버튼은 `USD v003 → 메쉬 v003` 처럼 바뀔 내용을 보여 줍니다. 목표 칸에서 모드와 버전을 고를 수 있고, 같은 모드의 다른 버전으로도 바꿀 수 있습니다.
   - 전환은 Ctrl+Z 한 번으로 되돌릴 수 있습니다.

모든 빌드와 전환 동작은 한 번의 Undo 로 되돌아가도록 만들어져 있습니다.

## USD 폴더 규칙

경로로 입력한 상위 USD 와 같은 폴더의 버전 폴더에서 모델 파일을 찾습니다.

```
.../asset/carC/model/
├── model.usd                              # 상위 USD (이 경로를 입력)
├── v001/
│   ├── carC_model_GRP.high_geom.usd       # high 모델 (필수)
│   └── carC_model_GRP.low_geom.usd        # low 모델 (없으면 high 만 불러옴)
└── v002/ ...
```

- 버전 폴더 안의 파일이나 버전 폴더를 직접 입력해도 됩니다.
- 모델 그룹 이름은 geom 파일의 최상위 prim 이름(`carC_model_GRP`)이고, low 는 `carC_model_low_GRP` 입니다.
- 메쉬 모드는 `usdImport` 로 불러온 뒤 shape 마다 `MaterialSet`, `USD_ATTR_subdivisionScheme` 어트리뷰트를 붙입니다.
- 불러온 모델 그룹에는 `beanPoleModelMode`, `beanPoleModelRole`, `beanPoleUsdFile`, `beanPoleUsdVersion` 어트리뷰트가 붙고, 씬 어디에 있어도 이 어트리뷰트로 찾습니다.

## 폴더 구조

```
beanPole/
├── __init__.py
├── buildBeanPole.py          코어 로직 + 메인 윈도우
├── buildBeanPoleUI.py        UI 위젯 / 레이아웃
├── buildBeanPoleUsd.py       USD 불러오기 / 전환
├── buildBeanPoleData.json    컨트롤러 커브 좌표
└── buildBeanPoleStyle.qss    UI 스타일
```

> 이 저장소는 포트폴리오용으로 툴의 주요 코드만 공개한 버전입니다. 구버전 코드와 설계 문서는 포함하지 않았습니다.

## 개발 메모

- Python 2.7 에서 우선 동작하고 Python 3 에서도 호환되는 문법만 사용합니다. (f-string, 타입 힌트 등 금지)
- UI 는 `.ui` 파일 없이 코드로 만들고, 스타일은 `buildBeanPoleStyle.qss` 에서만 정합니다.
- 노드 이름은 팀 네이밍 컨벤션 V2(`{Side}_{Function}_{PartName}_{Position}_{Index}_{Seq}_{Descriptor}`)를 따릅니다. `nameConvention` 모듈은 임포트하지 않고 코어 안에 같은 규칙을 내장해 사용합니다.
- 코드를 수정할 때마다 버전을 0.01 올리고, `buildBeanPole.py` / `buildBeanPoleUI.py` / `buildBeanPoleUsd.py` 의 `VERSION` 을 같은 값으로 맞춥니다. UI 하단에 표시되며 서로 다르면 "버전 불일치"로 나타납니다.
- 이 PC 에는 Maya 가 없어 정적 검사(`npx pyright`)만 하고, 실제 동작은 Maya 에서 확인합니다.
