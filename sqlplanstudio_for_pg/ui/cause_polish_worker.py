"""원인·개선방법 문장을 선택한 AI 모델로 다듬는다."""

from .i18n import tr, action as ui_action

from common.ai_profiles import AIProfile
from common.ai_text import AITextError
from common.ai_dispatch import ai_target
from common.ui_ai_worker import AIRequestWorker
from ..services.cause_polish import CausePolishSource, polish_causes


class CausePolishWorker(AIRequestWorker):
    def __init__(
        self, profile: AIProfile, source: CausePolishSource,
        revision: tuple[int, int], parent=None, *, deep: bool = False, improvements: bool = False,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self.deep = deep
        self.improvements = improvements
        self.model = ai_target(profile, 'deep' if deep else 'fast').model
        self.source = source
        self.revision = revision
        self.result: tuple[str, ...] | None = None
        self.error = ""

    def run(self) -> None:
        try:
            self.result = polish_causes(self._profile, self.source,
                                        improvements=self.improvements, deep=self.deep, **self.request_options)
        except AITextError as error:
            self.error = str(error)
        except Exception:
            # 예외 원문에는 API 키나 SQL 등 요청 내용이 포함될 수 있다.
            label = tr('ui.cause_polish_worker.ai_polish_1c84055b')
            self.error = tr('ui.cause_polish_worker.failed_check_the_ai_profile_and_input_bfd962dc', p0=label)
        finally:
            self.finish_request()
            self._profile = None
