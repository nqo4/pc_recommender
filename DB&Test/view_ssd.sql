-- SSD 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_storage)
--
-- 참고: opendb_storage 테이블은 SSD/HDD/SSHD가 storage_type 컬럼으로 함께 들어있음
--       (SSD 2505 / HDD 967 / SSHD 22 / 미상 2, 확인 완료)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   ssd_products, ssd_prices (다나와 크롤링)
--   opendb_storage (buildcores, storage_type='SSD'만 필터)
--   match_ssd (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_ssd_full AS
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
    o.interface       AS opendb_interface,

    -- 순차읽기/쓰기 속도: 다나와 실측값 최우선
    read_speed_spec.spec_value   AS sequential_read,
    write_speed_spec.spec_value  AS sequential_write,

    -- 다나와 전용 데이터: opendb에는 없는 내구성·상세 스펙
    controller_spec.spec_value   AS controller,
    thickness_spec.spec_value    AS thickness,
    mtbf_spec.spec_value         AS mtbf,
    tbw_spec.spec_value          AS tbw,
    read_iops_spec.spec_value    AS read_iops,
    write_iops_spec.spec_value   AS write_iops,

    m.match_confidence AS opendb_match_confidence,
    (read_speed_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM ssd_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM ssd_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_ssd m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_storage o
    ON o.opendb_id = m.opendb_id AND o.storage_type = 'SSD'
LEFT JOIN danawa_spec_summary read_speed_spec
    ON read_speed_spec.category='ssd' AND read_speed_spec.product_id=p.product_id AND read_speed_spec.spec_key='순차읽기'
LEFT JOIN danawa_spec_summary write_speed_spec
    ON write_speed_spec.category='ssd' AND write_speed_spec.product_id=p.product_id AND write_speed_spec.spec_key='순차쓰기'
LEFT JOIN danawa_spec_summary controller_spec
    ON controller_spec.category='ssd' AND controller_spec.product_id=p.product_id AND controller_spec.spec_key='컨트롤러'
LEFT JOIN danawa_spec_summary thickness_spec
    ON thickness_spec.category='ssd' AND thickness_spec.product_id=p.product_id AND thickness_spec.spec_key='두께'
LEFT JOIN danawa_spec_summary mtbf_spec
    ON mtbf_spec.category='ssd' AND mtbf_spec.product_id=p.product_id AND mtbf_spec.spec_key='MTBF'
LEFT JOIN danawa_spec_summary tbw_spec
    ON tbw_spec.category='ssd' AND tbw_spec.product_id=p.product_id AND tbw_spec.spec_key='TBW'
LEFT JOIN danawa_spec_summary read_iops_spec
    ON read_iops_spec.category='ssd' AND read_iops_spec.product_id=p.product_id AND read_iops_spec.spec_key='읽기IOPS'
LEFT JOIN danawa_spec_summary write_iops_spec
    ON write_iops_spec.category='ssd' AND write_iops_spec.product_id=p.product_id AND write_iops_spec.spec_key='쓰기IOPS'
WHERE p.name NOT LIKE '%중고%'
  AND p.name NOT LIKE '%노트북%'
  AND p.usage_type = 'consumer';
-- 조립 PC(신품/데스크탑/소비자용) 추천 목적상 중고·노트북용·서버(엔터프라이즈)용 SSD 제외

-- 사용 예시:
-- SELECT * FROM v_ssd_full WHERE danawa_name LIKE '%990 PRO%';
-- SELECT * FROM v_ssd_full ORDER BY latest_price ASC LIMIT 10;
