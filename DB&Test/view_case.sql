-- 케이스 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_case)
--
-- 참고: opendb_case에 케이스 호환성 체크용 핵심 필드가 들어있음
--       (max_video_card_length, max_cpu_cooler_height, supported_mb_form_factors)
--       -> 나중에 GPU/쿨러/보드 호환성 체크 로직에서 이 뷰를 기준으로 조인하면 됨
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   case_products, case_prices (다나와 크롤링, usage_type 컬럼 추가됨)
--   opendb_case (buildcores)
--   match_case (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_case_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.form_factor,
    o.supported_mb_form_factors,

    -- VGA 최대 장착 길이: 다나와 실측값 최우선, 없으면 buildcores 값 사용 (그래픽카드 호환성 체크용)
    COALESCE(
        CAST(REGEXP_SUBSTR(vga_length_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.max_video_card_length
    ) AS max_video_card_length_mm,

    -- CPU쿨러 최대 높이: 다나와 실측값 최우선, 없으면 buildcores 값 사용 (공랭 쿨러 호환성 체크용)
    COALESCE(
        CAST(REGEXP_SUBSTR(cooler_height_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.max_cpu_cooler_height
    ) AS max_cpu_cooler_height_mm,

    -- 지원 보드 규격: 다나와 실측 텍스트 최우선, 없으면 buildcores json 값
    COALESCE(supported_mb_spec.spec_value, o.supported_mb_form_factors) AS supported_mb_form_factors_text,

    -- 다나와 전용 데이터: opendb에는 없는 크기·파워·팬 실측 스펙
    width_spec.spec_value        AS width_mm,
    depth_spec.spec_value        AS depth_mm,
    height_spec.spec_value       AS height_mm,
    side_panel_spec.spec_value   AS side_panel_type,
    cooling_fan_spec.spec_value  AS cooling_fan,
    power_length_spec.spec_value AS psu_max_length,

    m.match_confidence AS opendb_match_confidence,
    (vga_length_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM case_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM case_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_case m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_case o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary vga_length_spec
    ON vga_length_spec.category='case' AND vga_length_spec.product_id=p.product_id AND vga_length_spec.spec_key='VGA 길이'
LEFT JOIN danawa_spec_summary cooler_height_spec
    ON cooler_height_spec.category='case' AND cooler_height_spec.product_id=p.product_id AND cooler_height_spec.spec_key='CPU쿨러 높이'
LEFT JOIN danawa_spec_summary supported_mb_spec
    ON supported_mb_spec.category='case' AND supported_mb_spec.product_id=p.product_id AND supported_mb_spec.spec_key='지원보드규격'
LEFT JOIN danawa_spec_summary width_spec
    ON width_spec.category='case' AND width_spec.product_id=p.product_id AND width_spec.spec_key='너비(W)'
LEFT JOIN danawa_spec_summary depth_spec
    ON depth_spec.category='case' AND depth_spec.product_id=p.product_id AND depth_spec.spec_key='깊이(D)'
LEFT JOIN danawa_spec_summary height_spec
    ON height_spec.category='case' AND height_spec.product_id=p.product_id AND height_spec.spec_key='높이(H)'
LEFT JOIN danawa_spec_summary side_panel_spec
    ON side_panel_spec.category='case' AND side_panel_spec.product_id=p.product_id AND side_panel_spec.spec_key='측면 패널 타입'
LEFT JOIN danawa_spec_summary cooling_fan_spec
    ON cooling_fan_spec.category='case' AND cooling_fan_spec.product_id=p.product_id AND cooling_fan_spec.spec_key='쿨링팬'
LEFT JOIN danawa_spec_summary power_length_spec
    ON power_length_spec.category='case' AND power_length_spec.product_id=p.product_id AND power_length_spec.spec_key='파워 장착 길이'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(랙마운트) 케이스 제외

-- 사용 예시:
-- SELECT * FROM v_case_full WHERE max_video_card_length_mm >= 340;
-- SELECT * FROM v_case_full WHERE form_factor = 'ATX' ORDER BY latest_price ASC;
