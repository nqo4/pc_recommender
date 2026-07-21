"""
API명세서.md 1.2 공통 응답 포맷을 모든 에러 응답에 일괄 적용하기 위한
DRF 커스텀 예외 핸들러.

*** 참고 ***
DRF의 APIException은 dict를 detail로 raise하면 response.data가
{"detail": ...} 형태가 아니라 그 dict를 그대로 사용한다.
(예: raise NotFound({"code": "X", "message": "Y"}) → response.data == {"code": "X", "message": "Y"})
이전 버전은 response.data.get("detail")만 보고 있어서 이 경우 항상 None이 나오는 버그가 있었다.
"""
from rest_framework.views import exception_handler


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return response

    data = response.data
    default_code = getattr(exc, "default_code", "error")

    if isinstance(data, dict) and "code" in data and "message" in data:
        # views.py에서 raise NotFound({"code": ..., "message": ...}) 식으로 직접 지정한 경우
        code = data["code"]
        message = data["message"]
    elif isinstance(data, dict) and "detail" in data:
        # DRF 기본 예외(예: 인증 실패 등)가 문자열 detail을 담은 경우
        code = default_code
        message = str(data["detail"])
    elif isinstance(data, dict):
        # 시리얼라이저 필드별 검증 오류: {"field_name": ["에러 메시지", ...], ...}
        code = "VALIDATION_ERROR"
        message = data
    elif isinstance(data, list):
        code = default_code
        message = "; ".join(str(item) for item in data)
    else:
        code = default_code
        message = str(data)

    response.data = {
        "success": False,
        "data": None,
        "error": {"code": str(code).upper(), "message": message},
    }
    return response
