"""Provider-aware structured Responses API client for desktop AI features."""

import json
from http.client import HTTPSConnection, HTTPException
from urllib.parse import quote
from .i18n import tr, msg


class AITextError(ValueError):
    """인증정보나 요청 원문을 포함하지 않는 사용자 표시용 오류."""


def require_api_key(api_key, mode='AI'):
    if not isinstance(api_key, str) or not api_key.strip():
        raise AITextError(tr('ai.preflight.missing_key', fallback='{mode} API Key is not configured. Open AI Settings and enter the key for this mode.', mode=mode))
    if any(character.isspace() or ord(character) < 32 for character in api_key):
        raise AITextError(tr('ai.preflight.invalid_key', fallback='{mode} API Key has an invalid format. Check AI Settings.', mode=mode))


_MAX_BYTES = 2 * 1024 * 1024
TEXT_ITEMS_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {"type": "string"}}},
    "required": ["items"],
    "additionalProperties": False,
}


def parse_text_items(text: str) -> tuple[str, ...]:
    """구조화된 문단 응답을 검증한다. 항목 수와 의미 검증은 호출자의 책임이다."""
    try:
        data = json.loads(text)
    except ValueError:
        raise AITextError(msg('AI 문장 결과의 형식이 올바르지 않아 적용하지 않았습니다.')) from None
    items = data.get("items") if isinstance(data, dict) else None
    return validate_text_items(items)


def validate_text_items(items: object) -> tuple[str, ...]:
    """파싱된 문장 배열을 공통 문단 형식으로 검증한다."""
    if not isinstance(items, list):
        raise AITextError(msg('AI 응답에 문장 항목이 없습니다.'))
    for item in items:
        if not isinstance(item, str) or any(
            character in "\n\r\u2028\u2029" or (ord(character) < 32 and character != "\t")
            for character in item
        ):
            raise AITextError(msg('AI 문장 결과의 항목 형식이 올바르지 않습니다.'))
    return tuple(item.strip() for item in items)


def request_ai_text(*, provider: str, **request) -> str:
    """기능별로 선택된 Provider에 요청한다. 미지원 Provider는 전송 전에 거절한다."""
    if provider in ('GPT', 'DEEPSEEK', 'CLAUDE', 'GEMINI'):
        return _request_structured_text(provider=provider, **request)
    raise AITextError(msg('선택한 AI Provider는 아직 지원하지 않습니다. GPT, DeepSeek, Claude 또는 Gemini를 선택하세요.'))


def request_gpt_text(**request) -> str:
    return _request_structured_text(provider='GPT', **request)


def _request_structured_text(
    *, provider: str, api_key: str, model: str, instructions: str, input_text: str,
    schema_name: str, output_schema: dict,
    reasoning_effort: str = "low", max_output_tokens: int = 8192, timeout: int = 60,
    cancellation=None, connection_ready=None,
) -> str:
    """선택 모델에 한 번 요청하고 완료된 메시지의 텍스트만 반환한다."""
    require_api_key(api_key, {'GPT': 'GPT', 'DEEPSEEK': 'DeepSeek', 'CLAUDE': 'Claude', 'GEMINI': 'Gemini'}.get(provider, provider))
    endpoints = {'GPT': ('api.openai.com', '/v1/responses'),
                 'DEEPSEEK': ('api.deepseek.com', '/responses'),
                 'CLAUDE': ('api.anthropic.com', '/v1/messages'),
                 'GEMINI': ('generativelanguage.googleapis.com', '/v1beta/models/' + quote(model, safe='') + ':generateContent')}
    if provider not in endpoints:
        raise AITextError('Unsupported AI provider')
    host, path = endpoints[provider]
    effort = reasoning_effort
    if provider == 'DEEPSEEK':
        effort = 'none' if reasoning_effort in ('none', 'minimal', 'low') else 'high'
    payload = {
        "model": model,
        "instructions": instructions,
        "input": input_text,
        "store": False,
        "reasoning": {"effort": effort},
        "max_output_tokens": max_output_tokens,
        "text": {"format": {
            "type": "json_schema", "name": schema_name,
            "strict": True, "schema": output_schema,
        }},
    }
    if provider == 'DEEPSEEK':
        payload.pop('store')
        payload['text']['format'].pop('strict')
    if provider == 'CLAUDE':
        from .ai_claude import build_payload
        payload = build_payload(model, instructions, input_text, output_schema, reasoning_effort, max_output_tokens)
    if provider == 'GEMINI':
        from .ai_gemini import build_payload
        payload = build_payload(model, instructions, input_text, output_schema, reasoning_effort, max_output_tokens)
        if model == 'gemini-4-argon':
            timeout = max(timeout, 180)
    headers = {'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'}
    if provider == 'CLAUDE':
        headers['anthropic-version'] = '2026-10-21'
    if provider == 'GEMINI':
        headers = {'x-goog-api-key': api_key, 'Content-Type': 'application/json'}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > _MAX_BYTES:
        raise AITextError(msg('AI에 전달할 SQL·실행계획·원인·참고정보 내용이 너무 큽니다.'))
    connection = HTTPSConnection(host, timeout=timeout)
    try:
        if connection_ready is not None:
            connection_ready(connection)
        if cancellation is not None and cancellation.is_set():
            raise AITextError(msg('AI 요청을 취소했습니다.'))
        if cancellation is not None:
            # Keep a socket reference for cancellation even when getresponse()
            # transfers a Connection: close socket to the response object.
            connection.connect()
            connection.auto_open = False
            if connection_ready is not None:
                connection_ready(connection)
            if cancellation.is_set():
                raise AITextError(msg('AI 요청을 취소했습니다.'))
        # 고정 HTTPS 주소로 전송하며 리다이렉트와 자동 재시도는 수행하지 않는다.
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        if response.status != 200:
            if response.status in (401, 403):
                message = msg('AI 인증 또는 접근 권한을 확인하세요.')
            elif response.status == 402:
                message = tr('ai.error.insufficient_balance',
                             fallback='{provider} API balance is insufficient (HTTP 402). Check your API account balance and top up.',
                             provider='DeepSeek' if provider == 'DEEPSEEK' else provider)
            elif response.status == 429:
                message = msg('AI 사용 한도 또는 요청 제한에 도달했습니다.')
            else:
                message = msg('AI 요청에 실패했습니다 (HTTP {p0}). 모델·API 설정을 확인하세요.', p0=response.status)
            raise AITextError(message)
        raw = response.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise AITextError(msg('AI 응답이 너무 커서 적용하지 않았습니다.'))
        data = json.loads(raw)
    except TimeoutError:
        raise AITextError(msg('AI 요청 시간이 초과되었습니다. 잠시 후 다시 시도하세요.')) from None
    except (OSError, HTTPException):
        if cancellation is not None and cancellation.is_set():
            raise AITextError(msg('AI 요청을 취소했습니다.')) from None
        raise AITextError(msg('AI 서버에 연결하지 못했습니다. 네트워크 상태를 확인하세요.')) from None
    except (ValueError, UnicodeError) as error:
        if isinstance(error, AITextError):
            raise
        raise AITextError(msg('AI 응답 형식을 읽을 수 없습니다.')) from None
    finally:
        if connection_ready is not None:
            connection_ready(None)
        connection.close()
    if provider == 'CLAUDE':
        from .ai_claude import parse_response
        return parse_response(data)
    if provider == 'GEMINI':
        from .ai_gemini import parse_response
        return parse_response(data)
    if not isinstance(data, dict) or data.get("status") != "completed":
        raise AITextError(msg('AI 응답이 완료되지 않아 기존 내용을 유지했습니다.'))
    output = data.get("output")
    if not isinstance(output, list):
        raise AITextError(msg('AI 응답에 결과 메시지가 없습니다.'))
    texts = []
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        if item.get("status") != "completed" or not isinstance(item.get("content"), list):
            raise AITextError(msg('AI 결과 메시지가 완료되지 않았습니다.'))
        for part in item["content"]:
            if not isinstance(part, dict):
                raise AITextError(msg('AI 결과 메시지 형식이 올바르지 않습니다.'))
            if part.get("type") == "refusal":
                raise AITextError(msg('AI가 문장 다듬기 요청을 처리하지 못했습니다.'))
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if not texts:
        raise AITextError(msg('AI 응답에 다듬어진 문장이 없습니다.'))
    return "".join(texts)
