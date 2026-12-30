-- Tasks and shared concepts for finance managers.
SELECT json_extract(o.properties, '$.code') AS code,
       json_extract(o.properties, '$.title') AS occupation,
       t.id AS task_id,
       json_extract(t.properties, '$.text') AS task,
       c.target AS concept_id
FROM nodes o
JOIN edges h ON h.source = o.id AND h.type = 'HAS_TASK'
JOIN nodes t ON t.id = h.target
JOIN edges c ON c.source = t.id AND c.type = 'INSTANCE_OF'
WHERE o.id = 'isco08:1211';

-- Exact-text concepts shared by the most occupations.
SELECT c.target AS concept_id,
       json_extract(n.properties, '$.text') AS task_text,
       count(DISTINCT h.source) AS occupation_count
FROM edges c
JOIN edges h ON h.target = c.source AND h.type = 'HAS_TASK'
JOIN nodes n ON n.id = c.target
WHERE c.type = 'INSTANCE_OF'
GROUP BY c.target
HAVING count(DISTINCT h.source) > 1
ORDER BY occupation_count DESC
LIMIT 20;

-- Raw assessments include historical superseded statements.
SELECT id,
       json_extract(properties, '$.target_id') AS task_id,
       json_extract(properties, '$.attribute_id') AS attribute,
       json_extract(properties, '$.value') AS value,
       json_extract(properties, '$.value_kind') AS value_kind,
       json_extract(properties, '$.confidence') AS confidence,
       json_extract(properties, '$.status') AS status,
       json_extract(properties, '$.context') AS context,
       json_extract(properties, '$.run_id') AS run_id
FROM nodes
WHERE type = 'Annotation'
LIMIT 10;
