-- Local (non-Docker) service URL overrides
-- Run this after postgres/init.sql when running services directly on localhost.

UPDATE api_services SET base_url = 'http://localhost:8001' WHERE service_name = 'user';
UPDATE api_services SET base_url = 'http://localhost:8002' WHERE service_name = 'product';
UPDATE api_services SET base_url = 'http://localhost:8003' WHERE service_name = 'order';
UPDATE api_services SET base_url = 'http://localhost:8004' WHERE service_name = 'payment';
