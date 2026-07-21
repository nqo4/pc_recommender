# PC Recommender Frontend

React + TypeScript + Vite 기반의 PC 사양 추천 시스템 프론트엔드입니다.

## 🚀 설치 및 실행

```bash
# 의존성 설치
npm install

# 개발 서버 실행 (http://localhost:3000)
npm run dev

# 프로덕션 빌드
npm run build

# 빌드 결과 미리보기
npm run preview
```

## 📁 프로젝트 구조

```
frontend/
├── src/
│   ├── pages/
│   │   └── BuildCreate.tsx   # 견적 생성 페이지 (게임 검색 통합)
│   ├── App.tsx               # 메인 앱 컴포넌트
│   ├── App.css               # 스타일
│   └── main.tsx              # 진입점
├── index.html
├── package.json
├── tsconfig.json
└── vite.config.ts
```

## 🎨 주요 기능

### 견적 생성 페이지 (`/`)

모든 기능이 하나의 페이지에 통합되어 있습니다:

1. **예산 입력**
   - 예산 금액 (원) 입력

2. **게임 검색 (자연어 기반)**
   - 게임 이름을 직접 입력하면 Steam API 를 통해 실시간 검색
   - Elasticsearch 기반 검색으로 향후 확장 예정
   - 검색 결과에서 원하는 게임 선택
   - 여러 게임 선택 가능

3. **PC 배치 위치**
   - 책상 위
   - 책상 아래
   - 미니 PC
   - 상관 없음

4. **RGB 선호도**
   - 화려
   - 보통
   - 없음

5. **냉각 옵션**
   - 수랭
   - 공랭

## 🔗 API 연동

백엔드 서버가 실행 중이어야 합니다:
```bash
# 백엔드 시작
cd ..
python manage.py runserver
```

프론트엔드에서 `/api` 요청은 자동으로 `http://localhost:8000/api` 로 프록시됩니다.

## 🛠️ 개발

### 코드 스타일
- TypeScript 사용
- React Hooks 기반
- CSS Modules 대신 일반 CSS 사용

### 컴포넌트 추가
```bash
# 새 페이지 생성
touch src/pages/NewPage.tsx
```

## 📦 배포

```bash
# 빌드
npm run build

# build/ 폴더가 생성됩니다
# 정적 파일 호스팅 서비스에 업로드
```

## 📝 참고

- [React 문서](https://react.dev/)
- [Vite 문서](https://vitejs.dev/)
- [TypeScript 문서](https://www.typescriptlang.org/)