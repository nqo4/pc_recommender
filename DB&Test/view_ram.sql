-- RAM 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_ram)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   ram_products, ram_prices (다나와 크롤링)
--   opendb_ram (buildcores)
--   match_ram (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_ram_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.ram_type,
    o.speed          AS opendb_speed_mhz,
    o.capacity       AS opendb_capacity_gb,
    o.modules_qty    AS opendb_modules_qty,
    o.cas_latency    AS opendb_cas_latency,

    -- 클럭(속도): 다나와 실측 텍스트 최우선, 없으면 buildcores 값으로 문자열 생성
    COALESCE(base_clock_spec.spec_value, CONCAT(o.speed, 'MHz')) AS speed,

    -- 램타이밍(CL): 다나와 실측값 최우선, 없으면 buildcores CL 값으로 대체
    COALESCE(timing_spec.spec_value, CONCAT('CL', o.cas_latency)) AS timing,

    -- 다나와 전용 데이터: opendb에는 없는 실물 스펙
    module_qty_spec.spec_value   AS module_qty,      -- 예: "2개"
    heatsink_spec.spec_value     AS heatsink,         -- 예: "포함" / "미포함"
    height_spec.spec_value       AS height_mm,        -- 예: "44mm"
    led_system_spec.spec_value   AS led_system,
    led_color_spec.spec_value    AS led_color,
    voltage_spec.spec_value      AS operating_voltage,

    m.match_confidence AS opendb_match_confidence,
    (timing_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM ram_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM ram_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_ram m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_ram o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary base_clock_spec
    ON base_clock_spec.category='ram' AND base_clock_spec.product_id=p.product_id AND base_clock_spec.spec_key='기본 클럭'
LEFT JOIN danawa_spec_summary timing_spec
    ON timing_spec.category='ram' AND timing_spec.product_id=p.product_id AND timing_spec.spec_key='램타이밍'
LEFT JOIN danawa_spec_summary module_qty_spec
    ON module_qty_spec.category='ram' AND module_qty_spec.product_id=p.product_id AND module_qty_spec.spec_key='램개수'
LEFT JOIN danawa_spec_summary heatsink_spec
    ON heatsink_spec.category='ram' AND heatsink_spec.product_id=p.product_id AND heatsink_spec.spec_key='히트싱크'
LEFT JOIN danawa_spec_summary height_spec
    ON height_spec.category='ram' AND height_spec.product_id=p.product_id AND height_spec.spec_key='높이'
LEFT JOIN danawa_spec_summary led_system_spec
    ON led_system_spec.category='ram' AND led_system_spec.product_id=p.product_id AND led_system_spec.spec_key='LED 시스템'
LEFT JOIN danawa_spec_summary led_color_spec
    ON led_color_spec.category='ram' AND led_color_spec.product_id=p.product_id AND led_color_spec.spec_key='LED색상'
LEFT JOIN danawa_spec_summary voltage_spec
    ON voltage_spec.category='ram' AND voltage_spec.product_id=p.product_id AND voltage_spec.spec_key='동작전압'
WHERE p.name NOT LIKE '%노트북%'
  AND p.name NOT LIKE '%중고%';
-- 데스크탑 조립 PC 추천 목적상 노트북용(SODIMM) 램은 제외

-- 사용 예시:
-- SELECT * FROM v_ram_full WHERE danawa_name LIKE '%DDR5-6000%';
-- SELECT * FROM v_ram_full ORDER BY latest_price ASC LIMIT 10;
