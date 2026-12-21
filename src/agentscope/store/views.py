"""SQL views. Kept as plain SQL so Alembic and init_db share one definition."""

LEADERBOARD_VIEW_NAME = "leaderboard"

# Baseline (unperturbed), public runs only. 'primary' is the one metric per task
# that makes scores comparable on the leaderboard (see SPEC.md section 7).
LEADERBOARD_VIEW_SQL = f"""
CREATE VIEW {LEADERBOARD_VIEW_NAME} AS
SELECT
  r.model_id                                                AS model_id,
  av.agent_id                                               AS agent_id,
  av.version                                                AS agent_version,
  t.type                                                    AS task_type,
  COUNT(*)                                                  AS n_runs,
  AVG(CASE WHEN r.status = 'success' THEN 1.0 ELSE 0.0 END) AS completion_rate,
  AVG(e.score)                                              AS mean_quality,
  AVG(r.latency_ms)                                         AS mean_latency_ms,
  AVG(r.cost_usd)                                           AS mean_cost_usd
FROM run r
JOIN agent_version av ON av.id = r.agent_version_id
JOIN task_case tc     ON tc.id = r.case_id
JOIN task t           ON t.id  = tc.task_id
LEFT JOIN evaluation e ON e.run_id = r.id AND e.metric = 'primary'
WHERE r.is_public = 1 AND r.perturbation_id = 'none'
GROUP BY r.model_id, av.agent_id, av.version, t.type
"""

DROP_LEADERBOARD_VIEW_SQL = f"DROP VIEW IF EXISTS {LEADERBOARD_VIEW_NAME}"
