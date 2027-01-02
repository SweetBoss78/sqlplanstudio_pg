"""Background AI work for the index design dialog; has no database executor."""

from .i18n import tr, action as ui_action

from PySide6.QtCore import QThread

from common.ai_text import AITextError
from common.ai_dispatch import ai_target
from common.ui_ai_worker import AIRequestWorker
from ..services.index_design import design_indexes, infer_index_target
from ..services.index_design_lookup import fetch_index_table, fetch_sql_access_paths
from .object_info import ObjectInfoWorker


class IndexLookupWorker(ObjectInfoWorker):
    """Existing indexes, plus what decides whether one of them can be changed."""
    table = None

    def run(self) -> None:
        super().run()
        if self.info is not None:
            try:
                self.table = fetch_index_table(self.profile, self.selected)
            except Exception:
                self.info = None
                self.error = tr('ui.object_info.object_lookup_failed_check_the_db_profile_metada_d1e2fd16')


class AccessPathWorker(QThread):
    def __init__(self, profile, selected, parent=None):
        super().__init__(parent)
        self.profile, self.selected = profile, selected
        self.result, self.error, self.cancelled = None, "", False

    def request_cancel(self):
        self.cancelled = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            self.result = fetch_sql_access_paths(self.profile, self.selected, interrupted=self.isInterruptionRequested)
        except InterruptedError:
            self.cancelled = True
        except Exception as error:
            self.error = str(error)


class IndexDesignWorker(AIRequestWorker):
    def __init__(self, profile, source, parent=None, *, target=None, indexes=None, strategy="auto",
                 index_table=None, access_paths=None, rules=()):
        super().__init__(parent)
        self.profile, self.source = profile, source
        self.target, self.indexes, self.strategy = target, indexes, strategy
        self.context = {'index_table': index_table, 'access_paths': access_paths, 'rules': rules}
        self.model = ai_target(profile, 'fast' if target is None else 'deep').model
        self.result = None
        self.error = ""

    def run(self) -> None:
        try:
            if self.target is None:
                self.result = infer_index_target(self.profile, self.source, **self.request_options)
            else:
                self.result = design_indexes(self.profile, self.source, self.target, self.indexes, self.strategy, **self.context, **self.request_options)
        except (AITextError, ValueError) as error:
            self.error = str(error)
        except Exception:
            self.error = tr('ui.index_design_worker.ai_index_analysis_failed_check_the_ai_profile_an_c4f41a47')
        finally:
            self.finish_request()
            self.profile = None
