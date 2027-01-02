# Tuning Booster for PostgreSQL

> Formerly **SQL Plan Studio**. Your existing settings and history are kept.

English | [한국어](README.ko.md)

A PostgreSQL tuning tool that a working SQL tuner built with AI to cut down their own workload.

- It reduces the work tuners repeat every day: measuring, analyzing, comparing and writing reports.
- AI can suggest and measure faster SQL, but the tuner makes the decisions.
- It works without AI. Connect an AI to make checking, rewriting and tuning SQL easier.

## Main features

- **Execution plan analysis:** Find the steps that use the most time and buffers, in a table or a graph.
- **AI SQL Tuning:** AI changes the SQL, runs it, and recommends SQL that is faster and returns the same result. It suggests indexes when they are needed, but never creates them.
- **AI SQL Checker:** Check SQL against 30 rules to follow when writing SQL.
- **AI SQL Rewrite:** Choose a tuning technique, compare the SQL before and after, then apply it.
- **Object analysis:** See table statistics, indexes, column usage and access paths.
- **Tuning report:** Create a report that compares the results before and after tuning.

## Screenshots

These screens use a sample database. The program is available in English, Korean, Japanese and Chinese.

**Execution plan analysis** - Shows each step's share of time and buffers to the left of the plan.

![Execution plan with time and buffer share per step](docs/images/execution_plan.png)

**Execution plan graph** - Shows the order of the steps. Steps with a heavier load are darker, and more rows make a thicker line.

![Execution plan drawn as a graph](docs/images/plan_graph.png)

**Before and after comparison** - Shows two registered SQL statements and their execution plans side by side.

![Before and after comparison of SQL and execution plans](docs/images/before_after.png)

**AI SQL Tuning** - AI changes the SQL, runs it, and compares the time and the result with the original.

![Original SQL and the faster SQL recommended by AI](docs/images/ai_tuning.png)

**AI SQL Rewrite** - Rewrites SQL with the help of AI.

![Original SQL and rewritten SQL side by side](docs/images/sql_rewrite.png)

**Access Path** - Parses the SQL that has been run and analyzes its access paths.

![Search conditions and matching indexes for a table](docs/images/access_path.png)

## Install (Windows x64)

1. Get `tuningbooster_pg_v….zip` from the [latest release](../../releases/latest).
2. Extract the whole folder. The program does not run if you move only the EXE.
3. Run `tuningbooster_pg_v….exe` in the folder. You do not need to install Python.

The program is not code-signed, so "Windows protected your PC" may appear. If you downloaded the file from this page, select `More info → Run anyway`.

## To use the AI features

The program is free, but **AI usage is not included.** To use the AI features, you need one of the following.

- **Paid subscription:** Subscribe to ChatGPT or Claude, then install Codex CLI or Claude Code on your PC and sign in.
- **API key:** Get an API key from OpenAI (GPT), Claude, Gemini or DeepSeek and register it in the program. You pay for what you use.

This is only for features that use AI, such as AI SQL Tuning, AI SQL Checker and AI SQL Rewrite. You can analyze execution plans, look up objects and create tuning reports without AI.

## Before you use it

- **Analyze and AI SQL Tuning actually run the SQL.** Be careful on production databases.
- **When you use an AI feature,** the SQL, execution plan and table information are sent to the AI service you registered.
- **Passwords and API keys** are stored in Windows Credential Manager.
- **Execution history** keeps SQL, database addresses and account names unencrypted. Be careful when you share the folder.
- Settings and history are in `%LOCALAPPDATA%\DBForge\SQLPlanStudio`.

## Run from source

Python 3.14 is required.

```
setup_tuningbooster.bat
run_tuningbooster.bat
```

To build the EXE, see [windows_distribution.md](sqlplanstudio_for_pg/docs/windows_distribution.md) (in Korean).

## License

Copyright (C) 2026-2027 Sweet Data Story

This program is free software under the [GNU GPL version 3](LICENSE) and comes with no warranty.
Third-party components are listed in [THIRD_PARTY_NOTICES.md](packaging/THIRD_PARTY_NOTICES.md).

## Contact

sweetdatastory@gmail.com · https://sweetdatastory.oopy.io
