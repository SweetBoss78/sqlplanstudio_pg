"""Run a selected-model SQL rewrite without blocking the UI event loop."""

from .i18n import tr, action as ui_action

from common.ai_profiles import AIProfile
from common.ai_rewrite_prompts import RewritePrompt
from common.ai_text import AITextError
from common.ai_dispatch import ai_target
from common.ui_ai_worker import AIRequestWorker
from ..services.sql_rewrite import SqlRewriteResult, SqlRewriteSource, rewrite_sql


class SqlRewriteWorker(AIRequestWorker):
    def __init__(self, profile: AIProfile, source: SqlRewriteSource, prompt: RewritePrompt, revision: int, parent=None, *, deep: bool = False):
        super().__init__(parent)
        self._profile = profile
        self.source = source
        self.prompt = prompt
        self.revision = revision
        self.deep = deep
        self.model = ai_target(profile, 'deep' if deep else 'fast').model
        self.result: SqlRewriteResult | None = None
        self.error = ""

    def run(self) -> None:
        try:
            self.result = rewrite_sql(self._profile, self.source, self.prompt, deep=self.deep, **self.request_options)
        except AITextError as error:
            self.error = str(error)
        except Exception:
            self.error = tr('ui.sql_rewrite_worker.ai_sql_rewrite_failed_check_the_ai_profile_and_i_88f16e80')
        finally:
            self.finish_request()
            self._profile = None
