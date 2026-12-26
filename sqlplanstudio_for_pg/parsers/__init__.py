"""UI 및 DB 연결 없이 사용할 수 있는 실행계획 파서."""

from .postgres import parse_postgresql

__all__ = ["parse_postgresql"]
