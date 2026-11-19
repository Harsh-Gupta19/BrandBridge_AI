"""Read-only eligibility audit; no captions or identifiers are exported.

`completion` separates the imported workflow states from new AI-finalized versions
(status model_prediction with field_metadata.completion.state = 'ai_finalized'), which are
AI-reviewed results, not human verification.
"""

import json

import psycopg
from database import DATABASE, DESTINATION, PORT, env_values
from psycopg.rows import dict_row

secret = env_values(DESTINATION / ".env.training")
with psycopg.connect(
    host="127.0.0.1",
    port=PORT,
    user="training_reader",
    password=secret["TRAINING_READER_PASSWORD"],
    dbname=DATABASE,
    row_factory=dict_row,
) as conn:
    conn.execute("SET TRANSACTION READ ONLY")
    rows = conn.execute("""SELECT d.data_provenance, a.status,
        CASE WHEN a.status = 'human_reviewed' THEN 'human_reviewed'
             WHEN a.field_metadata->'completion'->>'state' = 'ai_finalized' THEN 'ai_finalized'
             WHEN a.status = 'imported_finalized' THEN 'imported_finalized'
             ELSE 'incomplete' END AS completion,
        count(*) AS captions, count(DISTINCT p.creator_id) AS creators
      FROM public.creator_content_items p JOIN public.social_accounts s ON s.id=p.social_account_id
      JOIN annotation.dataset_membership d ON d.post_id=p.id
      JOIN annotation.current_post_annotations a ON a.post_id=p.id
      JOIN splits.creator_role r ON r.creator_id=p.creator_id
      WHERE s.platform='INSTAGRAM' AND r.role='pool'
      GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""").fetchall()
    assert sum(r["captions"] for r in rows) == 35252
    print(json.dumps(rows, indent=2))
