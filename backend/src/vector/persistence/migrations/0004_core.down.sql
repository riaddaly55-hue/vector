DROP INDEX ix_usage_decision;
ALTER TABLE usage_record DROP COLUMN routing_decision_id;
DROP TABLE core_task_event;
DROP TABLE core_task;
