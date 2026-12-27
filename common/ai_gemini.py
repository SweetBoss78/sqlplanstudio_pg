"""Gemini generateContent adaptation for structured desktop AI features."""

from .ai_text import AITextError
from .i18n import msg


def build_payload(model, instructions, input_text, output_schema, effort, max_tokens):
    # Argon includes reasoning in this limit; retain room for the final JSON.
    if model == 'gemini-4-argon':
        max_tokens = max(max_tokens, 32768)
    return {
        'systemInstruction': {'parts': [{'text': instructions}]},
        'contents': [{'role': 'user', 'parts': [{'text': input_text}]}],
        'generationConfig': {
            'maxOutputTokens': max_tokens,
            'thinkingConfig': {'thinkingLevel': 'LOW' if effort in ('none', 'minimal', 'low') else 'HIGH'},
            'responseFormat': {'text': {'mimeType': 'APPLICATION_JSON', 'schema': output_schema}},
        },
    }


def parse_response(data):
    if not isinstance(data, dict):
        raise AITextError(msg('Gemini 응답 형식을 읽을 수 없습니다.'))
    feedback = data.get('promptFeedback')
    if isinstance(feedback, dict) and feedback.get('blockReason'):
        raise AITextError(msg('Gemini가 요청을 거절하여 기존 내용을 유지했습니다.'))
    candidates = data.get('candidates')
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise AITextError(msg('Gemini 응답에 결과 메시지가 없습니다.'))
    candidate = candidates[0]
    if candidate.get('finishReason') != 'STOP':
        raise AITextError(msg('Gemini 응답이 완료되지 않아 기존 내용을 유지했습니다. 출력 한도 또는 요청 내용을 확인하세요.'))
    content = candidate.get('content')
    parts = content.get('parts') if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise AITextError(msg('Gemini 응답에 결과 메시지가 없습니다.'))
    text = ''.join(part['text'] for part in parts if isinstance(part, dict)
                   and not part.get('thought') and isinstance(part.get('text'), str))
    if not text.strip():
        raise AITextError(msg('Gemini 응답에 결과 메시지가 없습니다.'))
    return text
