-- 쿨러 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_cooler)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   cooler_products, cooler_prices (다나와 크롤링, usage_type 컬럼 추가됨)
--   opendb_cooler (buildcores)
--   match_cooler (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_cooler_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.water_cooled,
    o.radiator_size  AS opendb_radiator_size,
    o.fan_size        AS opendb_fan_size,
    o.cpu_sockets,

    -- 높이(공랭 쿨러 케이스 호환성 체크용): 다나와 실측값 최우선, 없으면 buildcores 값 사용
    COALESCE(
        CAST(REGEXP_SUBSTR(height_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.height
    ) AS height_mm,

    -- 라디에이터 크기(수랭 쿨러용): 다나와 실측값 최우선
    COALESCE(
        CAST(REGEXP_SUBSTR(radiator_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.radiator_size
    ) AS radiator_size_mm,

    -- 다나와 전용 데이터: opendb에는 없는 팬·소음·소켓 실측 스펙
    fan_count_spec.spec_value    AS fan_count,
    fan_size_spec.spec_value     AS fan_size,
    max_airflow_spec.spec_value  AS max_airflow,
    max_noise_spec.spec_value    AS max_noise,
    bearing_spec.spec_value      AS bearing,
    intel_socket_spec.spec_value AS intel_socket,
    amd_socket_spec.spec_value   AS amd_socket,
    led_spec.spec_value          AS led_system,
    tdp_spec.spec_value          AS tdp,

    m.match_confidence AS opendb_match_confidence,
    (fan_count_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM cooler_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM cooler_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_cooler m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_cooler o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary height_spec
    ON height_spec.category='cooler' AND height_spec.product_id=p.product_id AND height_spec.spec_key='높이'
LEFT JOIN danawa_spec_summary radiator_spec
    ON radiator_spec.category='cooler' AND radiator_spec.product_id=p.product_id AND radiator_spec.spec_key='라디에이터'
LEFT JOIN danawa_spec_summary fan_count_spec
    ON fan_count_spec.category='cooler' AND fan_count_spec.product_id=p.product_id AND fan_count_spec.spec_key='팬 개수'
LEFT JOIN danawa_spec_summary fan_size_spec
    ON fan_size_spec.category='cooler' AND fan_size_spec.product_id=p.product_id AND fan_size_spec.spec_key='팬 크기'
LEFT JOIN danawa_spec_summary max_airflow_spec
    ON max_airflow_spec.category='cooler' AND max_airflow_spec.product_id=p.product_id AND max_airflow_spec.spec_key='최대 풍량'
LEFT JOIN danawa_spec_summary max_noise_spec
    ON max_noise_spec.category='cooler' AND max_noise_spec.product_id=p.product_id AND max_noise_spec.spec_key='최대 팬소음'
LEFT JOIN danawa_spec_summary bearing_spec
    ON bearing_spec.category='cooler' AND bearing_spec.product_id=p.product_id AND bearing_spec.spec_key='베어링'
LEFT JOIN danawa_spec_summary intel_socket_spec
    ON intel_socket_spec.category='cooler' AND intel_socket_spec.product_id=p.product_id AND intel_socket_spec.spec_key='인텔 소켓'
LEFT JOIN danawa_spec_summary amd_socket_spec
    ON amd_socket_spec.category='cooler' AND amd_socket_spec.product_id=p.product_id AND amd_socket_spec.spec_key='AMD 소켓'
LEFT JOIN danawa_spec_summary led_spec
    ON led_spec.category='cooler' AND led_spec.product_id=p.product_id AND led_spec.spec_key='LED시스템'
LEFT JOIN danawa_spec_summary tdp_spec
    ON tdp_spec.category='cooler' AND tdp_spec.product_id=p.product_id AND tdp_spec.spec_key='TDP'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(1U/2U 랙마운트) 쿨러 제외

-- 사용 예시:
-- SELECT * FROM v_cooler_full WHERE water_cooled=1 ORDER BY opendb_radiator_size DESC;
