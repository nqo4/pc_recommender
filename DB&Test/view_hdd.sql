-- HDD 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_storage)
--
-- 참고: opendb_storage 테이블은 SSD/HDD/SSHD가 storage_type 컬럼으로 함께 들어있음
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   hdd_products, hdd_prices (다나와 크롤링, usage_type 컬럼 추가됨)
--   opendb_storage (buildcores, storage_type='HDD'만 필터)
--   match_hdd (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_hdd_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.storage_type,
    o.capacity       AS opendb_capacity_gb,
    o.form_factor,
    o.interface      AS opendb_interface,

    -- 다나와 전용 데이터: opendb에는 없는 물리·내구성 스펙
    recording_spec.spec_value    AS recording_method,   -- 기록방식 (CMR/SMR)
    thickness_spec.spec_value    AS thickness,
    weight_spec.spec_value       AS weight,
    warranty_spec.spec_value     AS warranty,

    m.match_confidence AS opendb_match_confidence,
    (recording_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM hdd_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM hdd_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_hdd m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_storage o
    ON o.opendb_id = m.opendb_id AND o.storage_type = 'HDD'
LEFT JOIN danawa_spec_summary recording_spec
    ON recording_spec.category='hdd' AND recording_spec.product_id=p.product_id AND recording_spec.spec_key='기록방식'
LEFT JOIN danawa_spec_summary thickness_spec
    ON thickness_spec.category='hdd' AND thickness_spec.product_id=p.product_id AND thickness_spec.spec_key='두께'
LEFT JOIN danawa_spec_summary weight_spec
    ON weight_spec.category='hdd' AND weight_spec.product_id=p.product_id AND weight_spec.spec_key='무게'
LEFT JOIN danawa_spec_summary warranty_spec
    ON warranty_spec.category='hdd' AND warranty_spec.product_id=p.product_id AND warranty_spec.spec_key='사용보증'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(엔터프라이즈) HDD 제외

-- 사용 예시:
-- SELECT * FROM v_hdd_full WHERE danawa_name LIKE '%IronWolf%';
-- SELECT * FROM v_hdd_full ORDER BY opendb_capacity_gb DESC LIMIT 10;
