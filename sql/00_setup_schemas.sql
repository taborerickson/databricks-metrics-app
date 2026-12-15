-- Bronze schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.bronze
    COMMENT 'Metric app: raw synthetic source data, loaded as received';
-- Silver schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.silver
    COMMENT 'Metric app: typed and standardized data';
-- Gold schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.gold
    COMMENT 'Metric app: dimensional model and view for reporting';
