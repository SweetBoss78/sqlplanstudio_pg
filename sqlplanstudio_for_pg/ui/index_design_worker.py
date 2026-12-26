"""Background AI work for the index design dialog; has no database executor."""

from .i18n import tr, action as ui_action

from common.ai_text import AITextError
from common.ai_dispatch import ai_target
from common.ui_ai_worker import AIRequestWorker
from ..services.index_design import design_indexes, infer_index_target


class IndexDesignWorker(AIRequestWorker):
    def __init__(self, profile, source, parent=None, *, target=None, indexes=None, strategy="auto"):
        super().__init__(parent)
        self.profile, self.source = profile, source
        self.target, self.indexes, self.strategy = target, indexes, strategy
        self.model = ai_target(profile, 'fast' if target is None else 'deep').model
        self.result = None
        self.error = ""

    def run(self) -> None:
        try:
            if self.target is None:
                self.result = infer_index_target(self.profile, self.source, **self.request_options)
            else:
                self.result = design_indexes(self.profile, self.source, self.target, self.indexes, self.strategy, **self.request_options)
        except (AITextError, ValueError) as error:
            self.error = str(error)
        except Exception:
            self.error = tr('ui.index_design_worker.ai_index_analysis_failed_check_the_ai_profile_an_c4f41a47')
        finally:
            self.finish_request()
            self.profile = None
