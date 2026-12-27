"""TypeSafe Jev Choice API. Never execute SQL or include secrets in errors."""

import json
import math
from http.client import HTTPSConnection, HTTPException

from .ai_text import AITextError, require_api_key
from .i18n import tr, msg


def request_jev_choices(*, api_key: str, model: str, state: dict, questions: dict,
                        cancellation=None, connection_ready=None) -> dict:
    def check_cancelled():
        if cancellation is not None and cancellation.is_set():
            raise AITextError(tr('ai.request.cancelled', fallback='AI request cancelled.'))

    check_cancelled()
    require_api_key(api_key, 'Choice (Jev)')
    limit = 4 * 1024 * 1024
    body = json.dumps({"model": model, "state": state, "questions": questions},
                      ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > limit:
        raise AITextError(msg('SQL·체크리스트 내용이 너무 큽니다.'))
    connection = HTTPSConnection("api.typesafe.ai", timeout=90)
    try:
        if connection_ready is not None:connection_ready(connection)
        check_cancelled()
        if cancellation is not None:
            connection.connect()
            connection.auto_open = False
            if connection_ready is not None:connection_ready(connection)
            check_cancelled()
        connection.request("POST", "/v1/systemone", body=body, headers={
            "Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
        })
        response = connection.getresponse()
        check_cancelled()
        if response.status != 200:
            messages = {
                400: msg('SQL·질문 길이 또는 Jev 요청 형식을 확인하세요.'),
                401: msg('Choice API Key를 확인하세요.'), 403: msg('Jev 모델 접근 권한을 확인하세요.'),
                413: msg('Jev에 전달할 내용이 너무 큽니다.'), 422: msg('체크리스트 질문·선택지 형식을 확인하세요.'),
                429: msg('Jev 요청 한도에 도달했습니다. 잠시 후 다시 시도하세요.'),
                529: msg('Jev 서버가 혼잡합니다. 잠시 후 다시 시도하세요.'),
            }
            raise AITextError(messages.get(response.status, msg('Jev 요청 실패 (HTTP {p0}).', p0=response.status)))
        raw = response.read(limit + 1)
        check_cancelled()
        if len(raw) > limit:
            raise AITextError(msg('Jev 응답이 너무 큽니다.'))
        data = json.loads(raw)
    except (TimeoutError, OSError, HTTPException):
        check_cancelled()
        raise AITextError(msg('Jev 서버 연결에 실패했거나 시간이 초과되었습니다.')) from None
    except (ValueError, UnicodeError) as error:
        if isinstance(error, AITextError):
            raise
        raise AITextError(msg('Jev 응답 형식을 읽을 수 없습니다.')) from None
    finally:
        if connection_ready is not None:connection_ready(None)
        connection.close()
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, dict) or set(answers) != set(questions):
        raise AITextError(msg('Jev 응답에 누락되거나 예상하지 못한 점검 항목이 있습니다.'))

    def probability(value):
        return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1

    for key, question in questions.items():
        answer = answers[key]
        if not isinstance(answer, dict) or answer.get("type") != "choice":
            raise AITextError(msg('Jev Choice 응답 형식이 올바르지 않습니다.'))
        probabilities = answer.get("probabilities")
        if (not isinstance(probabilities, dict) or set(probabilities) != set(question["criteria"])
                or not all(probability(value) for value in probabilities.values())
                or not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01)
                or not isinstance(answer.get("choice"), str) or answer["choice"] not in probabilities
                or not probability(answer.get("confidence"))):
            raise AITextError(msg('Jev 응답의 선택지 또는 확률이 올바르지 않습니다.'))
        if probabilities[answer["choice"]] + 0.000001 < max(probabilities.values()):
            raise AITextError(msg('Jev 선택 결과와 확률 분포가 일치하지 않습니다.'))
    check_cancelled()
    return data
