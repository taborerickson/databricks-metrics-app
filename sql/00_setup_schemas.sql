-- Prerequisite: the metric_app_poc catalog must exist before this script runs. 
-- Option 1: create it in the UI (Catalog > Create > Create catalog).
-- Option 2: use an existing catalog, such as workspace, by replacing
--      metric_app_poc in this script and in the other project files. 

-- Bronze schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.bronze
    COMMENT 'Metric app: raw synthetic source data, loaded as received';
-- Silver schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.silver
    COMMENT 'Metric app: typed and standardized data';
-- Gold schema
CREATE SCHEMA IF NOT EXISTS metric_app_poc.gold
    COMMENT 'Metric app: dimensional model and view for reporting';
