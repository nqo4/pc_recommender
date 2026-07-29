-- ============================================================
-- VGA (그래픽카드/GPU)
-- danawa_all_categories.sql의 다른 9개 카테고리와 동일한 패턴으로 작성
-- 실행 전: SET GLOBAL local_infile = 1; 로 서버 옵션을 켜두세요.
-- 실행 전: crawl_data/VGA.csv 경로가 실제 파일 위치와 맞는지 확인하세요.
-- ============================================================

USE danawa;
SET SQL_SAFE_UPDATES = 0;

DROP TABLE IF EXISTS stg_vga;
CREATE TABLE stg_vga (
    id     BIGINT UNSIGNED,
    name   VARCHAR(500),
    d1 TEXT, d2 TEXT, d3 TEXT, d4 TEXT, d5 TEXT,
    d6 TEXT, d7 TEXT, d8 TEXT, d9 TEXT, d10 TEXT,
    d11 TEXT, d12 TEXT, d13 TEXT, d14 TEXT, d15 TEXT,
    d16 TEXT, d17 TEXT, d18 TEXT, d19 TEXT, d20 TEXT
);

LOAD DATA LOCAL INFILE 'C:/Users/GN/Desktop/Project_File/Danawa-Crawler-master/crawl_data/VGA.csv'
INTO TABLE stg_vga
CHARACTER SET utf8mb4
FIELDS TERMINATED BY ','
OPTIONALLY ENCLOSED BY '"'
LINES TERMINATED BY '\n'
IGNORE 1 ROWS;

DROP TABLE IF EXISTS vga_products;
CREATE TABLE vga_products (
    product_id BIGINT UNSIGNED PRIMARY KEY,
    name       VARCHAR(500),
    brand      VARCHAR(100)
);

-- 다른 카테고리와 동일하게: 최신 날짜(d20) 가격이 없는(단종/비교불가) 상품은 제외
INSERT INTO vga_products (product_id, name, brand)
SELECT id, name, SUBSTRING_INDEX(name, ' ', 1)
FROM stg_vga
WHERE d20 IS NOT NULL
  AND TRIM(d20) <> '0'
  AND TRIM(d20) <> '';

SELECT 'VGA products' AS info, COUNT(*) AS cnt FROM vga_products;

DROP TABLE IF EXISTS vga_date_map;
CREATE TABLE vga_date_map (
    col_idx INT PRIMARY KEY,
    crawl_date DATETIME
);

-- VGA.csv 헤더에 실제로 찍힌 날짜값 그대로 사용
INSERT INTO vga_date_map (col_idx, crawl_date) VALUES
(1, '2026-07-01 13:24:55'),
(2, '2026-07-02 13:05:06'),
(3, '2026-07-03 12:48:37'),
(4, '2026-07-04 12:42:09'),
(5, '2026-07-05 13:00:42'),
(6, '2026-07-06 13:07:41'),
(7, '2026-07-07 12:58:02'),
(8, '2026-07-08 12:24:56'),
(9, '2026-07-09 12:50:38'),
(10, '2026-07-10 12:53:06'),
(11, '2026-07-11 12:19:34'),
(12, '2026-07-12 12:31:27'),
(13, '2026-07-13 12:34:19'),
(14, '2026-07-14 11:57:18'),
(15, '2026-07-15 11:55:35'),
(16, '2026-07-16 12:02:37'),
(17, '2026-07-17 12:18:36'),
(18, '2026-07-18 11:57:02'),
(19, '2026-07-19 12:27:05'),
(20, '2026-07-20 12:41:32');

DROP TABLE IF EXISTS vga_unpivot;
CREATE TABLE vga_unpivot (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    cell TEXT
);

INSERT INTO vga_unpivot (product_id, col_idx, cell)
SELECT id, 1, d1 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 2, d2 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 3, d3 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 4, d4 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 5, d5 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 6, d6 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 7, d7 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 8, d8 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 9, d9 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 10, d10 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 11, d11 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 12, d12 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 13, d13 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 14, d14 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 15, d15 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 16, d16 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 17, d17 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 18, d18 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 19, d19 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products)
UNION ALL SELECT id, 20, d20 FROM stg_vga WHERE id IN (SELECT product_id FROM vga_products);

DROP TABLE IF EXISTS vga_tokens;
CREATE TABLE vga_tokens (
    product_id BIGINT UNSIGNED,
    col_idx INT,
    token VARCHAR(500)
);

INSERT INTO vga_tokens (product_id, col_idx, token)
WITH RECURSIVE seq AS (
    SELECT 1 AS n
    UNION ALL
    SELECT n + 1 FROM seq WHERE n < 10
)
SELECT u.product_id, u.col_idx,
       TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(u.cell, '|', seq.n), '|', -1)) AS token
FROM vga_unpivot u
JOIN seq
  ON seq.n <= 1 + (LENGTH(u.cell) - LENGTH(REPLACE(u.cell, '|', '')))
WHERE u.cell IS NOT NULL
  AND TRIM(u.cell) NOT IN ('', '0');

DROP TABLE IF EXISTS vga_prices;
CREATE TABLE vga_prices (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED,
    crawl_date DATETIME,
    option_name VARCHAR(300),
    price INT UNSIGNED,
    KEY idx_product_date (product_id, crawl_date)
);

INSERT INTO vga_prices (product_id, crawl_date, option_name, price)
SELECT
    t.product_id,
    m.crawl_date,
    CASE WHEN LOCATE('_', t.token) > 0
         THEN TRIM(BOTH '_' FROM SUBSTRING(t.token, 1, CHAR_LENGTH(t.token) - CHAR_LENGTH(SUBSTRING_INDEX(t.token, '_', -1)) - 1))
         ELSE ''
    END AS option_name,
    CAST(REPLACE(SUBSTRING_INDEX(t.token, '_', -1), ',', '') AS UNSIGNED) AS price
FROM vga_tokens t
JOIN vga_date_map m ON m.col_idx = t.col_idx
WHERE t.token <> '0'
  AND SUBSTRING_INDEX(t.token, '_', -1) REGEXP '^[0-9,]+$';

SELECT 'VGA prices' AS info, COUNT(*) AS cnt FROM vga_prices;

-- 중간 작업 테이블 정리 (최종 결과인 vga_products, vga_prices만 남김)
DROP TABLE IF EXISTS stg_vga;
DROP TABLE IF EXISTS vga_unpivot;
DROP TABLE IF EXISTS vga_tokens;
DROP TABLE IF EXISTS vga_date_map;
