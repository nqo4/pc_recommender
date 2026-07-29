-- 모니터 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_monitor)
--
-- 참고: 다나와 요약 스펙은 명암비(1,000:1)/화면비(16:9) 등이 콜론 파싱 버그로 깨진 spec_key가 많아
--       신뢰할 수 있는 건 정제 완료한 '주사율' 하나뿐. 나머지 구조화 값은 opendb 우선.
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   monitor_products, monitor_prices (다나와 크롤링, usage_type 컬럼 없음 - 서버용 개념 없음)
--   opendb_monitor (buildcores)
--   match_monitor (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, spec_key='주사율'만 정제 완료)

USE danawa;

CREATE OR REPLACE VIEW v_monitor_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.screen_size,
    o.panel_type,
    o.resolution_h,
    o.resolution_v,

    -- 주사율: 다나와 실측값(정제 완료) 최우선, 없으면 buildcores 값 사용
    COALESCE(
        CAST(REGEXP_SUBSTR(refresh_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.refresh_rate
    ) AS refresh_rate_hz,

    m.match_confidence AS opendb_match_confidence,
    (refresh_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM monitor_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM monitor_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_monitor m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_monitor o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary refresh_spec
    ON refresh_spec.category='monitor' AND refresh_spec.product_id=p.product_id AND refresh_spec.spec_key='주사율'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%';
-- 신품 데스크탑 조립 PC 추천 목적상 중고·노트북용 모니터 제외
-- (모니터는 서버/워크스테이션 구분이 없는 카테고리라 usage_type 필터 없음)

-- 사용 예시:
-- SELECT * FROM v_monitor_full WHERE refresh_rate_hz >= 144 ORDER BY latest_price ASC;
