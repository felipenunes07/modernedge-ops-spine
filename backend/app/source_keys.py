"""Resolve stored record keys. Invoice citations may predate entity-qualified references."""

# Return only unambiguous aliases. Every other source uses its indexed key directly.
RESOLVED_SOURCES = """
WITH wanted(source, ref) AS (SELECT DISTINCT * FROM unnest(%s::text[], %s::text[])),
exact AS (
  SELECT w.source, w.ref, s.ref AS stored_ref FROM wanted w
  JOIN source_record s ON (s.source, s.ref)=(w.source, w.ref)
),
invoice_alias AS (
  SELECT w.source, w.ref, min(s.ref) AS stored_ref
  FROM wanted w JOIN source_record s ON s.source=w.source AND (
    w.ref = (s.data->>'invoice') || '#' || (s.data->>'line') OR
    w.ref = (s.data->>'entity') || '/' || (s.data->>'invoice') || '#' || (s.data->>'line')
  )
  WHERE w.source='invoice_line' AND NOT EXISTS (
       SELECT 1 FROM exact e WHERE (e.source,e.ref)=(w.source,w.ref))
  GROUP BY w.source, w.ref HAVING count(*)=1
),
resolved AS (SELECT * FROM exact UNION ALL SELECT * FROM invoice_alias)
"""
