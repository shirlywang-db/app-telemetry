-- Synthetic reinsurance treaties for the TreatyBot demo (no real data).
CREATE TABLE IF NOT EXISTS YOUR_CATALOG.observability.treatybot_treaties (
  treaty_id STRING, cedent STRING, region STRING, treaty_type STRING, line_of_business STRING,
  effective_date DATE, expiry_date DATE, retention_usd BIGINT, limit_usd BIGINT,
  quota_share_pct DOUBLE, commission_pct DOUBLE, recapture_years INT, governing_law STRING,
  arbitration_clause BOOLEAN, notes STRING
) COMMENT 'Synthetic treaties for TreatyBot monitoring demo';

INSERT OVERWRITE YOUR_CATALOG.observability.treatybot_treaties VALUES
('T-101','Northwind Life','Americas','Quota Share','Term Life',DATE'2024-01-01',DATE'2028-12-31',250000,5000000,50.0,12.5,10,'New York',true,'Standard YRT premium basis'),
('T-102','Contoso Assurance','Americas','Excess of Loss','Group Life',DATE'2023-07-01',DATE'2027-06-30',1000000,20000000,NULL,NULL,NULL,'Delaware',true,'Catastrophe layer, 2 reinstatements'),
('T-103','Fabrikam Mutual','EMEA','Surplus','Whole Life',DATE'2022-04-01',DATE'2032-03-31',500000,10000000,NULL,15.0,15,'England & Wales',true,'Lines up to 9x retention'),
('T-104','Litware Insurance','APAC','Quota Share','Critical Illness',DATE'2025-01-01',DATE'2029-12-31',150000,3000000,40.0,18.0,8,'Singapore',false,'Experience refund 50% of profit'),
('T-105','Tailspin Life','Americas','Coinsurance','Annuities',DATE'2021-10-01',DATE'2031-09-30',2000000,50000000,30.0,8.0,20,'Ontario',true,'Funds-withheld arrangement'),
('T-106','Adatum Re','EMEA','Excess of Loss','Disability',DATE'2024-06-01',DATE'2026-05-31',750000,15000000,NULL,NULL,NULL,'Germany',true,'Per-life XL, aggregate deductible 2M'),
('T-107','Woodgrove Life','APAC','Surplus','Term Life',DATE'2023-03-01',DATE'2033-02-28',300000,6000000,NULL,14.0,12,'Japan',false,'Japanese-language original controls'),
('T-108','Northwind Life','EMEA','Quota Share','Long-Term Care',DATE'2025-07-01',DATE'2030-06-30',400000,8000000,25.0,10.0,10,'Ireland',true,'Rate-increase sharing provision'),
('T-109','Contoso Assurance','APAC','Coinsurance','Universal Life',DATE'2022-11-01',DATE'2032-10-31',1200000,25000000,35.0,9.5,18,'Hong Kong',true,'Modified coinsurance, reserve credit'),
('T-110','Fabrikam Mutual','Americas','Quota Share','Group Health',DATE'2026-01-01',DATE'2027-12-31',100000,2000000,60.0,20.0,5,'Illinois',false,'Annual renewable, no recapture before year 5');
