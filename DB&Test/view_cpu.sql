-- CPU 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_cpu)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   cpu_products, cpu_prices (다나와 크롤링)
--   opendb_cpu (buildcores)
--   match_cpu (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_cpu_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.socket,
    o.cores_total,
    o.threads,
    o.microarchitecture,

    -- TDP: 다나와 실측값 최우선, 없으면 buildcores 값으로 대체
    COALESCE(
        CAST(REGEXP_SUBSTR(tdp_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.tdp
    ) AS tdp,

    -- 클럭: 다나와 실측 텍스트 최우선, 없으면 buildcores 값으로 문자열 생성
    COALESCE(base_clock_spec.spec_value, CONCAT(o.base_clock, 'GHz')) AS base_clock,
    COALESCE(max_clock_spec.spec_value, CONCAT(o.boost_clock, 'GHz')) AS boost_clock,

    -- buildcores에는 없는, 다나와 전용 데이터 (벤치마크 점수)
    cine_multi.spec_value  AS cinebench_r23_multi,
    cine_single.spec_value AS cinebench_r23_single,

    m.match_confidence AS opendb_match_confidence,
    (tdp_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM cpu_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM cpu_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_cpu m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_cpu o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary tdp_spec
    ON tdp_spec.category='cpu' AND tdp_spec.product_id=p.product_id AND tdp_spec.spec_key='TDP'
LEFT JOIN danawa_spec_summary base_clock_spec
    ON base_clock_spec.category='cpu' AND base_clock_spec.product_id=p.product_id AND base_clock_spec.spec_key='기본 클럭'
LEFT JOIN danawa_spec_summary max_clock_spec
    ON max_clock_spec.category='cpu' AND max_clock_spec.product_id=p.product_id AND max_clock_spec.spec_key='최대 클럭'
LEFT JOIN danawa_spec_summary cine_multi
    ON cine_multi.category='cpu' AND cine_multi.product_id=p.product_id AND cine_multi.spec_key='시네벤치R23(멀티)'
LEFT JOIN danawa_spec_summary cine_single
    ON cine_single.category='cpu' AND cine_single.product_id=p.product_id AND cine_single.spec_key='시네벤치R23(싱글)'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(EPYC)·워크스테이션(Threadripper PRO) CPU 제외

-- 사용 예시:
-- SELECT * FROM v_cpu_full WHERE danawa_name LIKE '%14400F%';
-- SELECT * FROM v_cpu_full ORDER BY cinebench_r23_multi DESC LIMIT 10;
