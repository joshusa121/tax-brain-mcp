"""도메인 입력 검증 예외. MCP 호출 경계가 출처·기준일 오류 봉투로 변환한다."""

from difflib import get_close_matches
from typing import get_args

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import PydanticCustomError


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _model(annotation):
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return next((m for a in get_args(annotation) if (m := _model(a))), None)


def validate(model, data, prefix=()):
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        errors = []
        for e in exc.errors(include_url=False):
            loc = e['loc']
            path = '.'.join(map(str, (*prefix, *loc))) or 'intake'
            message = e['msg'].removeprefix('Value error, ')
            if e['type'] == 'extra_forbidden':
                owner = model
                for part in loc[:-1]:
                    if isinstance(part, str) and owner and part in owner.model_fields:
                        owner = _model(owner.model_fields[part].annotation)
                close = get_close_matches(str(loc[-1]), owner.model_fields if owner else (), n=1, cutoff=0.5)
                message = '모르는 칸입니다. 삭제하거나 올바른 칸 이름으로 고치세요'
                if close:
                    message += f' ({loc[-1]} → {close[0]}?)'
            elif e['type'] == 'missing':
                message = '필수값을 입력하세요'
            elif e['type'] == 'greater_than_equal':
                message = f"{e['ctx']['ge']} 이상을 입력하세요"
            elif e['type'] == 'less_than_equal':
                message = f"{e['ctx']['le']} 이하를 입력하세요"
            elif e['type'].startswith('date'):
                message = '날짜를 YYYY-MM-DD 형식으로 입력하세요'
            elif e['type'].startswith(('int', 'float')):
                message = '유효한 숫자를 입력하세요. 금액은 원 단위 정수입니다'
            elif e['type'] == 'literal_error':
                message = f"허용된 값 중 하나를 입력하세요: {e['ctx']['expected']}"
            elif e['type'] in {'list_type', 'dict_type', 'model_type', 'model_attributes_type'}:
                message = '스키마에 맞는 객체 또는 배열을 입력하세요'
            elif e['type'] not in {'value_error', 'input_error'}:
                message = f'입력값을 스키마 형식에 맞게 고치세요 ({message})'
            errors.append({'type': PydanticCustomError('input_error', f'{path}: {message}'),
                           'loc': (*prefix, *loc), 'input': e.get('input')})
        raise ValidationError.from_exception_data('입력 오류', errors) from exc
