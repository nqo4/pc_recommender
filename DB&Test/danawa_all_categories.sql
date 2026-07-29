-- 다나와 크롤링 데이터 전체 17개 카테고리 적재 스크립트
-- 단종/가격비교불가(최신 날짜 가격 없음) 상품 자동 제외
-- 실행 전: CREATE DATABASE danawa DEFAULT CHARACTER SET utf8mb4; 로 DB를 먼저 만들어두세요.
-- 실행 전: SET GLOBAL local_infile = 1; 로 서버 옵션을 켜두세요.

USE danawa;
SET SQL_SAFE_UPDATES = 0;

-- ============================================================
-- CPU
-- ============================================================
DROP TABLE IF EXISTS stg_cpu;
CREATE TABLE stg_cpu (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/CPU.csv'
INTO TABLE stg_cpu
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS cpu_products;
CREATE TABLE cpu_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO cpu_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_cpu
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'CPU products' AS info, COUNT(*) AS cnt FROM cpu_products;

DROP TABLE IF EXISTS cpu_date_map;
CREATE TABLE cpu_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO cpu_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:21:08'),
(2, '2026-07-02 13:00:40'),
(3, '2026-07-03 12:44:20'),
(4, '2026-07-04 12:37:31'),
(5, '2026-07-05 12:56:18'),
(6, '2026-07-06 13:03:12'),
(7, '2026-07-07 12:53:48'),
(8, '2026-07-08 12:20:41'),
(9, '2026-07-09 12:46:19'),
(10, '2026-07-10 12:48:46'),
(11, '2026-07-11 12:15:17'),
(12, '2026-07-12 12:26:26'),
(13, '2026-07-13 12:29:49'),
(14, '2026-07-14 11:52:35'),
(15, '2026-07-15 11:50:50'),
(16, '2026-07-16 11:57:46'),
(17, '2026-07-17 12:14:52'),
(18, '2026-07-18 11:52:19'),
(19, '2026-07-19 12:22:54'),
(20, '2026-07-20 12:36:54');

DROP TABLE IF EXISTS cpu_unpivot;
CREATE TABLE cpu_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO cpu_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 2, d2 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 3, d3 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 4, d4 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 5, d5 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 6, d6 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 7, d7 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 8, d8 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 9, d9 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 10, d10 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 11, d11 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 12, d12 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 13, d13 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 14, d14 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 15, d15 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 16, d16 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 17, d17 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 18, d18 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 19, d19 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products)
UNION ALL SELECT id, 20, d20 FROM stg_cpu WHERE id IN (SELECT product_id FROM cpu_products);

DROP TABLE IF EXISTS cpu_tokens;
CREATE TABLE cpu_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO cpu_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM cpu_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS cpu_prices;
CREATE TABLE cpu_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO cpu_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM cpu_tokens t
JOIN cpu_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'CPU prices' AS info, COUNT(*) AS cnt FROM cpu_prices;

-- 중간 작업 테이블 정리 (최종 결과인 cpu_products, cpu_prices만 남김)
DROP TABLE IF EXISTS stg_cpu;
DROP TABLE IF EXISTS cpu_unpivot;
DROP TABLE IF EXISTS cpu_tokens;
DROP TABLE IF EXISTS cpu_date_map;

-- ============================================================
-- RAM
-- ============================================================
DROP TABLE IF EXISTS stg_ram;
CREATE TABLE stg_ram (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/RAM.csv'
INTO TABLE stg_ram
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS ram_products;
CREATE TABLE ram_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO ram_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_ram
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'RAM products' AS info, COUNT(*) AS cnt FROM ram_products;

DROP TABLE IF EXISTS ram_date_map;
CREATE TABLE ram_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO ram_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:22:21'),
(2, '2026-07-02 13:02:41'),
(3, '2026-07-03 12:46:18'),
(4, '2026-07-04 12:39:43'),
(5, '2026-07-05 12:58:12'),
(6, '2026-07-06 13:05:16'),
(7, '2026-07-07 12:55:43'),
(8, '2026-07-08 12:22:41'),
(9, '2026-07-09 12:48:08'),
(10, '2026-07-10 12:50:42'),
(11, '2026-07-11 12:17:14'),
(12, '2026-07-12 12:28:43'),
(13, '2026-07-13 12:31:49'),
(14, '2026-07-14 11:54:43'),
(15, '2026-07-15 11:52:56'),
(16, '2026-07-16 11:59:49'),
(17, '2026-07-17 12:16:29'),
(18, '2026-07-18 11:54:31'),
(19, '2026-07-19 12:25:04'),
(20, '2026-07-20 12:38:55');

DROP TABLE IF EXISTS ram_unpivot;
CREATE TABLE ram_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO ram_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 2, d2 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 3, d3 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 4, d4 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 5, d5 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 6, d6 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 7, d7 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 8, d8 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 9, d9 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 10, d10 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 11, d11 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 12, d12 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 13, d13 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 14, d14 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 15, d15 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 16, d16 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 17, d17 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 18, d18 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 19, d19 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products)
UNION ALL SELECT id, 20, d20 FROM stg_ram WHERE id IN (SELECT product_id FROM ram_products);

DROP TABLE IF EXISTS ram_tokens;
CREATE TABLE ram_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO ram_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM ram_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS ram_prices;
CREATE TABLE ram_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO ram_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM ram_tokens t
JOIN ram_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'RAM prices' AS info, COUNT(*) AS cnt FROM ram_prices;

-- 중간 작업 테이블 정리 (최종 결과인 ram_products, ram_prices만 남김)
DROP TABLE IF EXISTS stg_ram;
DROP TABLE IF EXISTS ram_unpivot;
DROP TABLE IF EXISTS ram_tokens;
DROP TABLE IF EXISTS ram_date_map;

-- ============================================================
-- MBoard
-- ============================================================
DROP TABLE IF EXISTS stg_mboard;
CREATE TABLE stg_mboard (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/MBoard.csv'
INTO TABLE stg_mboard
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS mboard_products;
CREATE TABLE mboard_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO mboard_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_mboard
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'MBoard products' AS info, COUNT(*) AS cnt FROM mboard_products;

DROP TABLE IF EXISTS mboard_date_map;
CREATE TABLE mboard_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO mboard_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:21:08'),
(2, '2026-07-02 13:00:40'),
(3, '2026-07-03 12:44:20'),
(4, '2026-07-04 12:37:31'),
(5, '2026-07-05 12:56:18'),
(6, '2026-07-06 13:03:12'),
(7, '2026-07-07 12:53:48'),
(8, '2026-07-08 12:20:41'),
(9, '2026-07-09 12:46:19'),
(10, '2026-07-10 12:48:46'),
(11, '2026-07-11 12:15:17'),
(12, '2026-07-12 12:26:26'),
(13, '2026-07-13 12:29:49'),
(14, '2026-07-14 11:52:35'),
(15, '2026-07-15 11:50:50'),
(16, '2026-07-16 11:57:46'),
(17, '2026-07-17 12:14:52'),
(18, '2026-07-18 11:52:19'),
(19, '2026-07-19 12:22:54'),
(20, '2026-07-20 12:36:54');

DROP TABLE IF EXISTS mboard_unpivot;
CREATE TABLE mboard_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO mboard_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 2, d2 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 3, d3 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 4, d4 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 5, d5 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 6, d6 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 7, d7 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 8, d8 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 9, d9 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 10, d10 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 11, d11 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 12, d12 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 13, d13 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 14, d14 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 15, d15 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 16, d16 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 17, d17 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 18, d18 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 19, d19 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products)
UNION ALL SELECT id, 20, d20 FROM stg_mboard WHERE id IN (SELECT product_id FROM mboard_products);

DROP TABLE IF EXISTS mboard_tokens;
CREATE TABLE mboard_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO mboard_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM mboard_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS mboard_prices;
CREATE TABLE mboard_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO mboard_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM mboard_tokens t
JOIN mboard_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'MBoard prices' AS info, COUNT(*) AS cnt FROM mboard_prices;

-- 중간 작업 테이블 정리 (최종 결과인 mboard_products, mboard_prices만 남김)
DROP TABLE IF EXISTS stg_mboard;
DROP TABLE IF EXISTS mboard_unpivot;
DROP TABLE IF EXISTS mboard_tokens;
DROP TABLE IF EXISTS mboard_date_map;

-- ============================================================
-- SSD
-- ============================================================
DROP TABLE IF EXISTS stg_ssd;
CREATE TABLE stg_ssd (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/SSD.csv'
INTO TABLE stg_ssd
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS ssd_products;
CREATE TABLE ssd_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO ssd_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_ssd
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'SSD products' AS info, COUNT(*) AS cnt FROM ssd_products;

DROP TABLE IF EXISTS ssd_date_map;
CREATE TABLE ssd_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO ssd_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:22:09'),
(2, '2026-07-02 13:03:46'),
(3, '2026-07-03 12:47:19'),
(4, '2026-07-04 12:40:39'),
(5, '2026-07-05 12:59:12'),
(6, '2026-07-06 13:06:04'),
(7, '2026-07-07 12:56:44'),
(8, '2026-07-08 12:23:39'),
(9, '2026-07-09 12:49:09'),
(10, '2026-07-10 12:51:40'),
(11, '2026-07-11 12:18:52'),
(12, '2026-07-12 12:30:15'),
(13, '2026-07-13 12:33:29'),
(14, '2026-07-14 11:56:16'),
(15, '2026-07-15 11:54:18'),
(16, '2026-07-16 12:01:26'),
(17, '2026-07-17 12:17:57'),
(18, '2026-07-18 11:56:01'),
(19, '2026-07-19 12:25:04'),
(20, '2026-07-20 12:40:16');

DROP TABLE IF EXISTS ssd_unpivot;
CREATE TABLE ssd_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO ssd_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 2, d2 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 3, d3 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 4, d4 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 5, d5 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 6, d6 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 7, d7 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 8, d8 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 9, d9 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 10, d10 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 11, d11 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 12, d12 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 13, d13 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 14, d14 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 15, d15 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 16, d16 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 17, d17 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 18, d18 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 19, d19 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products)
UNION ALL SELECT id, 20, d20 FROM stg_ssd WHERE id IN (SELECT product_id FROM ssd_products);

DROP TABLE IF EXISTS ssd_tokens;
CREATE TABLE ssd_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO ssd_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM ssd_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS ssd_prices;
CREATE TABLE ssd_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO ssd_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM ssd_tokens t
JOIN ssd_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'SSD prices' AS info, COUNT(*) AS cnt FROM ssd_prices;

-- 중간 작업 테이블 정리 (최종 결과인 ssd_products, ssd_prices만 남김)
DROP TABLE IF EXISTS stg_ssd;
DROP TABLE IF EXISTS ssd_unpivot;
DROP TABLE IF EXISTS ssd_tokens;
DROP TABLE IF EXISTS ssd_date_map;

-- ============================================================
-- HDD
-- ============================================================
DROP TABLE IF EXISTS stg_hdd;
CREATE TABLE stg_hdd (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/HDD.csv'
INTO TABLE stg_hdd
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS hdd_products;
CREATE TABLE hdd_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO hdd_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_hdd
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'HDD products' AS info, COUNT(*) AS cnt FROM hdd_products;

DROP TABLE IF EXISTS hdd_date_map;
CREATE TABLE hdd_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO hdd_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:24:24'),
(2, '2026-07-02 13:05:55'),
(3, '2026-07-03 12:49:27'),
(4, '2026-07-04 12:42:42'),
(5, '2026-07-05 13:01:20'),
(6, '2026-07-06 13:08:10'),
(7, '2026-07-07 12:58:54'),
(8, '2026-07-08 12:25:46'),
(9, '2026-07-09 12:51:13'),
(10, '2026-07-10 12:53:49'),
(11, '2026-07-11 12:20:54'),
(12, '2026-07-12 12:32:36'),
(13, '2026-07-13 12:35:39'),
(14, '2026-07-14 11:58:27'),
(15, '2026-07-15 11:56:26'),
(16, '2026-07-16 12:03:40'),
(17, '2026-07-17 12:19:47'),
(18, '2026-07-18 11:58:08'),
(19, '2026-07-19 12:27:05'),
(20, '2026-07-20 12:42:35');

DROP TABLE IF EXISTS hdd_unpivot;
CREATE TABLE hdd_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO hdd_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 2, d2 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 3, d3 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 4, d4 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 5, d5 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 6, d6 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 7, d7 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 8, d8 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 9, d9 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 10, d10 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 11, d11 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 12, d12 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 13, d13 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 14, d14 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 15, d15 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 16, d16 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 17, d17 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 18, d18 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 19, d19 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products)
UNION ALL SELECT id, 20, d20 FROM stg_hdd WHERE id IN (SELECT product_id FROM hdd_products);

DROP TABLE IF EXISTS hdd_tokens;
CREATE TABLE hdd_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO hdd_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM hdd_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS hdd_prices;
CREATE TABLE hdd_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO hdd_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM hdd_tokens t
JOIN hdd_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'HDD prices' AS info, COUNT(*) AS cnt FROM hdd_prices;

-- 중간 작업 테이블 정리 (최종 결과인 hdd_products, hdd_prices만 남김)
DROP TABLE IF EXISTS stg_hdd;
DROP TABLE IF EXISTS hdd_unpivot;
DROP TABLE IF EXISTS hdd_tokens;
DROP TABLE IF EXISTS hdd_date_map;

-- ============================================================
-- Power
-- ============================================================
DROP TABLE IF EXISTS stg_power;
CREATE TABLE stg_power (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/Power.csv'
INTO TABLE stg_power
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS power_products;
CREATE TABLE power_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO power_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_power
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'Power products' AS info, COUNT(*) AS cnt FROM power_products;

DROP TABLE IF EXISTS power_date_map;
CREATE TABLE power_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO power_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:25:55'),
(2, '2026-07-02 13:07:26'),
(3, '2026-07-03 12:50:59'),
(4, '2026-07-04 12:44:16'),
(5, '2026-07-05 13:02:56'),
(6, '2026-07-06 13:09:46'),
(7, '2026-07-07 13:00:25'),
(8, '2026-07-08 12:27:16'),
(9, '2026-07-09 12:52:40'),
(10, '2026-07-10 12:55:24'),
(11, '2026-07-11 12:22:24'),
(12, '2026-07-12 12:34:10'),
(13, '2026-07-13 12:36:51'),
(14, '2026-07-14 12:00:06'),
(15, '2026-07-15 11:57:59'),
(16, '2026-07-16 12:05:18'),
(17, '2026-07-17 12:20:54'),
(18, '2026-07-18 11:59:41'),
(19, '2026-07-19 12:29:15'),
(20, '2026-07-20 12:44:14');

DROP TABLE IF EXISTS power_unpivot;
CREATE TABLE power_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO power_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 2, d2 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 3, d3 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 4, d4 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 5, d5 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 6, d6 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 7, d7 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 8, d8 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 9, d9 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 10, d10 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 11, d11 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 12, d12 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 13, d13 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 14, d14 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 15, d15 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 16, d16 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 17, d17 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 18, d18 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 19, d19 FROM stg_power WHERE id IN (SELECT product_id FROM power_products)
UNION ALL SELECT id, 20, d20 FROM stg_power WHERE id IN (SELECT product_id FROM power_products);

DROP TABLE IF EXISTS power_tokens;
CREATE TABLE power_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO power_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM power_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS power_prices;
CREATE TABLE power_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO power_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM power_tokens t
JOIN power_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'Power prices' AS info, COUNT(*) AS cnt FROM power_prices;

-- 중간 작업 테이블 정리 (최종 결과인 power_products, power_prices만 남김)
DROP TABLE IF EXISTS stg_power;
DROP TABLE IF EXISTS power_unpivot;
DROP TABLE IF EXISTS power_tokens;
DROP TABLE IF EXISTS power_date_map;

-- ============================================================
-- Cooler
-- ============================================================
DROP TABLE IF EXISTS stg_cooler;
CREATE TABLE stg_cooler (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/Cooler.csv'
INTO TABLE stg_cooler
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS cooler_products;
CREATE TABLE cooler_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO cooler_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_cooler
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'Cooler products' AS info, COUNT(*) AS cnt FROM cooler_products;

DROP TABLE IF EXISTS cooler_date_map;
CREATE TABLE cooler_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO cooler_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:28:12'),
(2, '2026-07-02 13:10:04'),
(3, '2026-07-03 12:53:36'),
(4, '2026-07-04 12:47:00'),
(5, '2026-07-05 13:05:24'),
(6, '2026-07-06 13:12:26'),
(7, '2026-07-07 13:02:54'),
(8, '2026-07-08 12:29:57'),
(9, '2026-07-09 12:55:13'),
(10, '2026-07-10 12:58:13'),
(11, '2026-07-11 12:25:28'),
(12, '2026-07-12 12:37:27'),
(13, '2026-07-13 12:40:05'),
(14, '2026-07-14 12:03:32'),
(15, '2026-07-15 12:01:24'),
(16, '2026-07-16 12:08:34'),
(17, '2026-07-17 12:23:47'),
(18, '2026-07-18 12:02:58'),
(19, '2026-07-19 12:31:16'),
(20, '2026-07-20 12:47:40');

DROP TABLE IF EXISTS cooler_unpivot;
CREATE TABLE cooler_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO cooler_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 2, d2 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 3, d3 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 4, d4 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 5, d5 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 6, d6 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 7, d7 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 8, d8 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 9, d9 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 10, d10 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 11, d11 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 12, d12 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 13, d13 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 14, d14 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 15, d15 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 16, d16 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 17, d17 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 18, d18 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 19, d19 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products)
UNION ALL SELECT id, 20, d20 FROM stg_cooler WHERE id IN (SELECT product_id FROM cooler_products);

DROP TABLE IF EXISTS cooler_tokens;
CREATE TABLE cooler_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO cooler_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM cooler_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS cooler_prices;
CREATE TABLE cooler_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO cooler_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM cooler_tokens t
JOIN cooler_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'Cooler prices' AS info, COUNT(*) AS cnt FROM cooler_prices;

-- 중간 작업 테이블 정리 (최종 결과인 cooler_products, cooler_prices만 남김)
DROP TABLE IF EXISTS stg_cooler;
DROP TABLE IF EXISTS cooler_unpivot;
DROP TABLE IF EXISTS cooler_tokens;
DROP TABLE IF EXISTS cooler_date_map;

-- ============================================================
-- Case
-- ============================================================
DROP TABLE IF EXISTS stg_case;
CREATE TABLE stg_case (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/Case.csv'
INTO TABLE stg_case
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS case_products;
CREATE TABLE case_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO case_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_case
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'Case products' AS info, COUNT(*) AS cnt FROM case_products;

DROP TABLE IF EXISTS case_date_map;
CREATE TABLE case_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO case_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:30:17'),
(2, '2026-07-02 13:16:00'),
(3, '2026-07-03 12:59:15'),
(4, '2026-07-04 12:52:43'),
(5, '2026-07-05 13:11:18'),
(6, '2026-07-06 13:18:35'),
(7, '2026-07-07 13:08:39'),
(8, '2026-07-08 12:35:45'),
(9, '2026-07-09 13:00:56'),
(10, '2026-07-10 13:04:21'),
(11, '2026-07-11 12:32:15'),
(12, '2026-07-12 12:43:02'),
(13, '2026-07-13 12:46:21'),
(14, '2026-07-14 12:10:12'),
(15, '2026-07-15 12:07:54'),
(16, '2026-07-16 12:15:21'),
(17, '2026-07-17 12:29:17'),
(18, '2026-07-18 12:09:33'),
(19, '2026-07-19 12:33:16'),
(20, '2026-07-20 12:54:23');

DROP TABLE IF EXISTS case_unpivot;
CREATE TABLE case_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO case_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 2, d2 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 3, d3 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 4, d4 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 5, d5 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 6, d6 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 7, d7 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 8, d8 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 9, d9 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 10, d10 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 11, d11 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 12, d12 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 13, d13 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 14, d14 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 15, d15 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 16, d16 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 17, d17 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 18, d18 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 19, d19 FROM stg_case WHERE id IN (SELECT product_id FROM case_products)
UNION ALL SELECT id, 20, d20 FROM stg_case WHERE id IN (SELECT product_id FROM case_products);

DROP TABLE IF EXISTS case_tokens;
CREATE TABLE case_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO case_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM case_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS case_prices;
CREATE TABLE case_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO case_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM case_tokens t
JOIN case_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'Case prices' AS info, COUNT(*) AS cnt FROM case_prices;

-- 중간 작업 테이블 정리 (최종 결과인 case_products, case_prices만 남김)
DROP TABLE IF EXISTS stg_case;
DROP TABLE IF EXISTS case_unpivot;
DROP TABLE IF EXISTS case_tokens;
DROP TABLE IF EXISTS case_date_map;

-- ============================================================
-- Monitor
-- ============================================================
DROP TABLE IF EXISTS stg_monitor;
CREATE TABLE stg_monitor (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/Monitor.csv'
INTO TABLE stg_monitor
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS monitor_products;
CREATE TABLE monitor_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

INSERT INTO monitor_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_monitor
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'Monitor products' AS info, COUNT(*) AS cnt FROM monitor_products;

DROP TABLE IF EXISTS monitor_date_map;
CREATE TABLE monitor_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

INSERT INTO monitor_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:26:10'),
(2, '2026-07-02 13:07:30'),
(3, '2026-07-03 12:51:04'),
(4, '2026-07-04 12:44:39'),
(5, '2026-07-05 13:03:01'),
(6, '2026-07-06 13:10:06'),
(7, '2026-07-07 13:00:38'),
(8, '2026-07-08 12:27:28'),
(9, '2026-07-09 12:53:07'),
(10, '2026-07-10 12:55:45'),
(11, '2026-07-11 12:22:27'),
(12, '2026-07-12 12:34:14'),
(13, '2026-07-13 12:37:09'),
(14, '2026-07-14 12:00:13'),
(15, '2026-07-15 11:58:20'),
(16, '2026-07-16 12:05:29'),
(17, '2026-07-17 12:21:02'),
(18, '2026-07-18 11:59:49'),
(19, '2026-07-19 12:29:15'),
(20, '2026-07-20 12:44:18');

DROP TABLE IF EXISTS monitor_unpivot;
CREATE TABLE monitor_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO monitor_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 2, d2 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 3, d3 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 4, d4 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 5, d5 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 6, d6 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 7, d7 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 8, d8 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 9, d9 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 10, d10 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 11, d11 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 12, d12 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 13, d13 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 14, d14 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 15, d15 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 16, d16 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 17, d17 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 18, d18 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 19, d19 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products)
UNION ALL SELECT id, 20, d20 FROM stg_monitor WHERE id IN (SELECT product_id FROM monitor_products);

DROP TABLE IF EXISTS monitor_tokens;
CREATE TABLE monitor_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO monitor_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM monitor_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS monitor_prices;
CREATE TABLE monitor_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO monitor_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM monitor_tokens t
JOIN monitor_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'Monitor prices' AS info, COUNT(*) AS cnt FROM monitor_prices;

-- 중간 작업 테이블 정리 (최종 결과인 monitor_products, monitor_prices만 남김)
DROP TABLE IF EXISTS stg_monitor;
DROP TABLE IF EXISTS monitor_unpivot;
DROP TABLE IF EXISTS monitor_tokens;
DROP TABLE IF EXISTS monitor_date_map;
