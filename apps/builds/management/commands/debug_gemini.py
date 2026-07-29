"""
[신설] Gemini API 연동이 실제로 작동하는지 단계별로 확인하는 진단 커맨드.

GEMINI_API_KEY를 .env에 넣었어도, 다음 중 하나라도 안 되면 조용히 폴백으로
넘어가서 "왜 안 되는지" 알기 어렵다 — 이 커맨드는 각 단계를 하나씩 확인하고
실패 지점을 명확히 보여준다.

사용 예:
  python manage.py debug_gemini
"""
from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Gemini API 연동 상태를 단계별로 진단한다."

    def handle(self, *args, **options):
        # ① API 키가 Django settings에 실제로 로드됐는지
        self.stdout.write("① GEMINI_API_KEY 로드 확인...")
        api_key = getattr(settings, "GEMINI_API_KEY", "")
        if not api_key:
            self.stdout.write(self.style.ERROR(
                "  키가 비어있습니다. .env 파일에 GEMINI_API_KEY=... 가 있는지, "
                "그리고 config/settings.py가 있는 바로 그 .env를 읽고 있는지 확인하세요."
            ))
            return
        masked = api_key[:4] + "..." + api_key[-4:] if len(api_key) > 8 else "(짧음)"
        self.stdout.write(self.style.SUCCESS(f"  키 로드됨: {masked} (길이 {len(api_key)}자)"))

        # ② google-genai 패키지 설치 확인
        self.stdout.write("\n② google-genai 패키지 확인...")
        try:
            from google import genai  # noqa: F401
        except ImportError as exc:
            self.stdout.write(self.style.ERROR(
                f"  패키지가 안 보입니다: {exc}\n"
                "  -> pip install google-genai 로 설치해보세요(가상환경 켜져 있는지도 확인)."
            ))
            return
        self.stdout.write(self.style.SUCCESS("  설치 확인됨"))

        # ③ 클라이언트 생성
        self.stdout.write("\n③ Gemini 클라이언트 생성...")
        from apps.builds.services.gemini_client import get_client
        client = get_client()
        if client is None:
            self.stdout.write(self.style.ERROR(
                "  클라이언트 생성 실패 — 위 ①②는 통과했는데도 실패했다면 API 키 형식이 "
                "잘못됐거나 만료됐을 수 있습니다. Django 서버 콘솔 로그에 뜬 "
                "'Gemini 클라이언트 생성 실패: ...' 뒤의 구체적인 에러도 같이 확인해보세요."
            ))
            return
        self.stdout.write(self.style.SUCCESS("  클라이언트 생성 성공"))

        # ④ 실제 호출
        self.stdout.write("\n④ 실제 Gemini 호출 테스트...")
        from apps.builds.services.gemini_client import generate
        response = generate(
            "다음 질문에 숫자로만 답하세요: 1+1은?",
            temperature=0.0, max_output_tokens=20, json_output=False,
        )
        if response is None:
            self.stdout.write(self.style.ERROR(
                "  호출 실패(None 반환) — 네트워크 문제, API 키 권한 문제, 또는 할당량 초과일 "
                "수 있습니다. Django 서버 콘솔에 뜬 'Gemini 호출 실패: ...' 뒤의 구체적인 "
                "에러 메시지를 확인해보세요(예: 401=키 문제, 429=할당량 초과)."
            ))
            return
        self.stdout.write(self.style.SUCCESS(f"  응답 수신: {response!r}"))

        self.stdout.write(self.style.SUCCESS(
            "\n모든 단계 통과 — Gemini 연동이 정상 작동합니다. "
            "이제 견적 생성 시 FPS 추정/업그레이드 해설 등이 폴백이 아니라 실제 AI 추정치를 씁니다."
        ))
