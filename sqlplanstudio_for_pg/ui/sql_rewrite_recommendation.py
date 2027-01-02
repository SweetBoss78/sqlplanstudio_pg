"""Reuse Checker metadata consent and collection for SQL Rewrite."""

from dataclasses import replace

from PySide6.QtWidgets import QDialog, QMessageBox

from common.ai_rewrite_prompts import RewritePromptError, load_rewrite_prompts
from ..services.sql_check_metadata import metadata_payload
from .i18n import tr
from .sql_check_workflow import SqlCheckWorkflow


def prepare_rewrite_context(main, profile, source, prompt):
    workflow = SqlCheckWorkflow(profile, main.selected_connection, source.full_sql,
                                {'sections': []}, main, metadata_only=True)
    if prompt.id != 'recommend_rewrite':
        prefix = ('rewrite.paginate_before_details' if prompt.id == 'paginate_before_details'
                  else 'rewrite.metadata')
        workflow.setWindowTitle(prompt.label)
        workflow.message.setText(tr(prefix + ('.metadata_consent'
            if main.selected_connection is not None else '.no_db')))
        workflow.allow_button.setText(tr(prefix + '.with_metadata'))
        workflow.sql_only_button.setText(tr(prefix + '.without_metadata'))
        workflow._prepare_initial_size()
    main._sql_check_dialog = workflow
    main._set_ai_sql_scope(workflow, source.statement_start_utf16, source.statement_end_utf16)
    main._update_execution_controls()
    # Capture the visible plan before metadata work; do not run SQL to obtain one.
    include_plan = prompt.id in ('recommend_rewrite', 'paginate_before_details')
    plan = main.plan_editor.plan_text() if include_plan else None
    try:
        if workflow.exec() != QDialog.DialogCode.Accepted or main._closing:
            return None
        if main.sql_editor.toPlainText() != source.document_sql:
            QMessageBox.warning(main, tr('ui.plan_input.ai_rewrite_db607362'),
                                tr('ui.main_window.the_sql_changed_after_the_request_the_ai_result__0f9c0fe0'))
            return None
        context = {**(prompt.context or {}), 'metadata_report': workflow.metadata_report}
        if include_plan:
            context['execution_plan'] = plan
        context.pop('object_information', None)
        if prompt.id == 'recommend_rewrite':
            try:
                techniques = load_rewrite_prompts(main.sql_editor._rewrite_prompts_path)
            except RewritePromptError as error:
                QMessageBox.warning(main, tr('ui.plan_input.ai_rewrite_db607362'), str(error))
                return None
            context['technique_catalog'] = [
                {'id': item.id, 'name': item.label, 'guidance': item.instructions}
                for item in techniques if item.id != 'recommend_rewrite']
        if workflow.object_information:
            context['object_information'] = metadata_payload(workflow.object_information)
        return replace(prompt, context=context)
    finally:
        main._set_ai_sql_scope(workflow)
        main._sql_check_dialog = None
        workflow.deleteLater()
        main._update_execution_controls()
        if main._closing:
            main.close()
