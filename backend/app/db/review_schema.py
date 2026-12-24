"""Add nullable evidence identity fields without rewriting or guessing historical data."""
from sqlalchemy import inspect, text


def upgrade_review_identity(engine):
    fields = {"action_drafts": {"review_head_sha": "VARCHAR(64)"},
              "pull_requests": {"head_sha": "VARCHAR(64)", "merge_sha": "VARCHAR(64)"},
              "workflow_runs": {"head_sha": "VARCHAR(64)", "pr_heads": "JSON", "run_attempt": "INTEGER", "details_refresh": "JSON"}}
    with engine.begin() as conn:
        schema = inspect(conn)
        for table, columns in fields.items():
            if not schema.has_table(table):
                continue
            existing = {c["name"] for c in schema.get_columns(table)}
            for column, sql_type in columns.items():
                if column not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
