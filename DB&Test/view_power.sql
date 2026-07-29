-- 파워(PSU) 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_psu)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   power_products, power_prices (다나와 크롤링, usage_type 컬럼 추가됨)
--   opendb_psu (buildcores)
--   match_power (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_power_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.wattage        AS opendb_wattage,
    o.form_factor,
    o.efficiency_rating,
    o.length         AS opendb_length_mm,

    -- 정격출력(W): 다나와 실측값 최우선, 없으면 buildcores 값 사용
    COALESCE(
        CAST(REGEXP_SUBSTR(output_capacity_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.wattage
    ) AS wattage,

    -- 깊이(길이): 다나와 실측값 최우선, 없으면 buildcores 값 사용 (케이스 파워 호환성 체크용)
    COALESCE(
        CAST(REGEXP_SUBSTR(depth_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.length
    ) AS depth_mm,

    -- 다나와 전용 데이터: opendb에는 없는 커넥터·인증 스펙
    main_power_spec.spec_value   AS main_power_connector,
    pcie8_spec.spec_value        AS pcie_8pin,
    pcie16_spec.spec_value       AS pcie_16pin_12vhpwr,
    twelve_v_spec.spec_value     AS twelve_v_availability,
    eta_cert_spec.spec_value     AS eta_certification,

    m.match_confidence AS opendb_match_confidence,
    (output_capacity_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM power_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM power_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_power m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_psu o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary output_capacity_spec
    ON output_capacity_spec.category='power' AND output_capacity_spec.product_id=p.product_id AND output_capacity_spec.spec_key='출력 용량(W)'
LEFT JOIN danawa_spec_summary depth_spec
    ON depth_spec.category='power' AND depth_spec.product_id=p.product_id AND depth_spec.spec_key='깊이'
LEFT JOIN danawa_spec_summary main_power_spec
    ON main_power_spec.category='power' AND main_power_spec.product_id=p.product_id AND main_power_spec.spec_key='메인전원'
LEFT JOIN danawa_spec_summary pcie8_spec
    ON pcie8_spec.category='power' AND pcie8_spec.product_id=p.product_id AND pcie8_spec.spec_key='PCIe 8핀(6+2)'
LEFT JOIN danawa_spec_summary pcie16_spec
    ON pcie16_spec.category='power' AND pcie16_spec.product_id=p.product_id AND pcie16_spec.spec_key='PCIe 16핀(12+4)'
LEFT JOIN danawa_spec_summary twelve_v_spec
    ON twelve_v_spec.category='power' AND twelve_v_spec.product_id=p.product_id AND twelve_v_spec.spec_key='+12V 가용률'
LEFT JOIN danawa_spec_summary eta_cert_spec
    ON eta_cert_spec.category='power' AND eta_cert_spec.product_id=p.product_id AND eta_cert_spec.spec_key='ETA인증'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(CRPS/Redundant) 파워 제외

-- 사용 예시:
-- SELECT * FROM v_power_full WHERE wattage >= 850 ORDER BY latest_price ASC;
