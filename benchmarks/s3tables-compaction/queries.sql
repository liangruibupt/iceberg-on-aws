-- Query set run identically against A and B by Athena (04) and DuckDB (05).
-- {t} is replaced by the engine-specific table reference.
-- Q1 full scan of every column (worst case for small files)
SELECT count(*), sum(trip_distance), sum(total_amount), sum(passenger_count + vendor_id + pu_location_id + do_location_id + payment_type), max(pickup_ts), sum(fare_amount + tip_amount), max(length(note)) FROM {t};
-- Q2 aggregate over a few columns (column pruning)
SELECT payment_type, count(*) AS trips, round(avg(total_amount), 2) AS avg_total FROM {t} WHERE fare_amount > 0 GROUP BY payment_type ORDER BY trips DESC;
-- Q3 selective time filter (min/max pruning; data is not sorted, so pruning is weak)
SELECT vendor_id, count(*) FROM {t} WHERE pickup_ts BETWEEN timestamp '2024-03-01 00:00:00' AND timestamp '2024-03-07 23:59:59' GROUP BY vendor_id;
-- Q4 top-N on a join-like key
SELECT pu_location_id, do_location_id, count(*) AS n FROM {t} GROUP BY 1, 2 ORDER BY n DESC LIMIT 20;
