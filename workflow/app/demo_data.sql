-- A second, clearly fictional voyage for the demo: six samples taken, none barcoded yet, so the scanning screen has work to do.
-- Safe to run again: it replaces the voyage.   psql -f app/demo_data.sql
BEGIN;
DELETE FROM sample WHERE voyage_id = 'DEMO2027_V02';
INSERT INTO voyage (voyage_id, project_name, contact) VALUES ('DEMO2027_V02', 'DEMO voyage for the front-end demonstration (not real data)', 'demo@example.org')
  ON CONFLICT (voyage_id) DO UPDATE SET project_name = EXCLUDED.project_name;
INSERT INTO sample (voyage_id, samp_name, sample_type, entry_source, filter_no, sampling_start, sampling_end, decimal_latitude, decimal_longitude,
                    coordinate_uncertainty_m, samp_size, samp_size_unit)
SELECT 'DEMO2027_V02', 'DEMO2027-' || lpad(i::text, 3, '0'), 'sample', 'quokka_log', i,
       timestamptz '2027-02-03 01:00:00+00' + (i - 1) * interval '3 hours', timestamptz '2027-02-03 01:30:00+00' + (i - 1) * interval '3 hours',
       round((-34.20 - (i - 1) * 0.42)::numeric, 5), round((151.60 - (i - 1) * 0.21 + (i % 2) * 0.08)::numeric, 5), 3500, 4200 + i * 35, 'mL'
FROM generate_series(1, 6) AS i;
COMMIT;
