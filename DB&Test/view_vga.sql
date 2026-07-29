-- VGA(그래픽카드) 통합 뷰: 다나와 실측 스펙 + buildcores(opendb_gpu) 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_gpu)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   vga_products (다나와 크롤링, usage_type/is_used/vram_gb 컬럼 추가됨)
--   vga_prices
--   opendb_gpu (opendb_gpu_load.sql 실행 완료)
--   match_vga (match_vga.py 실행 완료)
--   danawa_spec_summary (상세페이지 스크래퍼 결과)

USE danawa;

CREATE OR REPLACE VIEW v_vga_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    p.vram_gb,
    p.usage_type,
    p.is_used,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: opendb 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.chipset,
    o.tdp            AS opendb_tdp,
    o.interface,

    -- 카드 길이(mm, 케이스 호환성 체크용): 다나와 실측값 최우선, 없으면 opendb 값 사용
    COALESCE(
        CAST(REGEXP_SUBSTR(length_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.length_mm
    ) AS card_length_mm,

    -- 다나와 전용 실측 스펙
    stream_proc_spec.spec_value   AS stream_processor,
    boost_clock_spec.spec_value   AS boost_clock,
    base_clock_spec.spec_value    AS base_clock,
    power_port_spec.spec_value    AS power_port,
    usage_power_spec.spec_value   AS usage_power,
    thickness_spec.spec_value     AS thickness,

    m.match_confidence AS opendb_match_confidence,
    (stream_proc_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM vga_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM vga_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_vga m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_gpu o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary stream_proc_spec
    ON stream_proc_spec.category='vga' AND stream_proc_spec.product_id=p.product_id AND stream_proc_spec.spec_key='스트림 프로세서'
LEFT JOIN danawa_spec_summary boost_clock_spec
    ON boost_clock_spec.category='vga' AND boost_clock_spec.product_id=p.product_id AND boost_clock_spec.spec_key='부스트클럭'
LEFT JOIN danawa_spec_summary base_clock_spec
    ON base_clock_spec.category='vga' AND base_clock_spec.product_id=p.product_id AND base_clock_spec.spec_key='베이스클럭'
LEFT JOIN danawa_spec_summary power_port_spec
    ON power_port_spec.category='vga' AND power_port_spec.product_id=p.product_id AND power_port_spec.spec_key='전원 포트'
LEFT JOIN danawa_spec_summary usage_power_spec
    ON usage_power_spec.category='vga' AND usage_power_spec.product_id=p.product_id AND usage_power_spec.spec_key='사용전력'
LEFT JOIN danawa_spec_summary thickness_spec
    ON thickness_spec.category='vga' AND thickness_spec.product_id=p.product_id AND thickness_spec.spec_key='두께'
LEFT JOIN danawa_spec_summary length_spec
    ON length_spec.category='vga' AND length_spec.product_id=p.product_id AND length_spec.spec_key='가로(길이)'
WHERE p.name NOT LIKE '%중고%'
  AND p.usage_type = 'gaming'
  AND p.is_used = 0;
-- 조립 PC(신품/데스크탑/게이밍용) 추천 목적상 사무용·워크스테이션·서버·중고 GPU 제외
-- (usage_type='office' 선택 시엔 이 조건을 usage_type='office'로 바꿔서 별도 조회)

-- 사용 예시:
-- SELECT * FROM v_vga_full WHERE vram_gb >= 12 ORDER BY latest_price ASC;
-- 케이스 호환성 체크 예시:
-- SELECT g.danawa_name, g.card_length_mm, c.danawa_name, c.max_video_card_length_mm
-- FROM v_vga_full g JOIN v_case_full c ON g.card_length_mm <= c.max_video_card_length_mm;
