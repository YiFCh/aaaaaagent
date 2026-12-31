ALTER TABLE orders ADD COLUMN shipped_at timestamptz, ADD COLUMN last_update_at timestamptz;
-- Only backfill the original fictional shipment. Never refresh dates on restart.
UPDATE orders SET shipped_at=now()-interval '100 hours', last_update_at=now()-interval '80 hours'
WHERE store_id='N' AND code='D41' AND tracking='DEMO-001' AND status='已发货';
