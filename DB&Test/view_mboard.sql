-- 메인보드 통합 뷰: 다나와 실측 스펙 + buildcores 매칭 스펙을 하나로 합침
-- 우선순위: 다나와 상세페이지 실측값(danawa_spec_summary) > buildcores 매칭값(opendb_mboard)
--
-- 전제조건: 아래 테이블들이 이미 존재해야 함
--   mboard_products, mboard_prices (다나와 크롤링)
--   opendb_mboard (buildcores)
--   match_mboard (매칭 결과)
--   danawa_spec_summary (상세페이지 스크래퍼 결과, 없으면 자동으로 buildcores 값만 사용됨)

USE danawa;

CREATE OR REPLACE VIEW v_mboard_full AS
SELECT
    p.product_id,
    p.name           AS danawa_name,
    p.brand,
    latest.price     AS latest_price,
    latest.crawl_date AS price_date,

    -- 구조화된 스펙: buildcores 매칭 결과 사용 (high/medium 신뢰도만 채택)
    o.socket,
    o.chipset        AS opendb_chipset,
    o.form_factor,
    o.ram_type,
    o.ram_max        AS opendb_ram_max_gb,
    o.ram_slots,

    -- 메모리 최대 용량: 다나와 실측값 최우선, 없으면 buildcores 값 사용
    COALESCE(
        CAST(REGEXP_SUBSTR(mem_capacity_spec.spec_value, '[0-9]+') AS UNSIGNED),
        o.ram_max
    ) AS ram_max_gb,

    -- 다나와 전용 데이터: opendb에는 없는 I/O·전원부 실측 스펙
    sata3_spec.spec_value        AS sata3_ports,
    m2_spec.spec_value           AS m2_slots,
    m2_conn_spec.spec_value      AS m2_connection,
    pcie_ver_spec.spec_value     AS pcie_version,
    pcie_x16_spec.spec_value     AS pcie_x16_slots,
    lan_chipset_spec.spec_value  AS lan_chipset,
    audio_chipset_spec.spec_value AS audio_chipset,
    usb_a_spec.spec_value        AS usb_a_ports,
    usb_c_spec.spec_value        AS usb_c_ports,
    fan_header_spec.spec_value   AS fan_headers,
    vrm_spec.spec_value          AS vrm_phase,

    m.match_confidence AS opendb_match_confidence,
    (mem_capacity_spec.spec_value IS NOT NULL) AS has_scraped_detail
FROM mboard_products p
LEFT JOIN (
    SELECT product_id, price, crawl_date,
           ROW_NUMBER() OVER (PARTITION BY product_id ORDER BY crawl_date DESC) AS rn
    FROM mboard_prices
) latest ON latest.product_id = p.product_id AND latest.rn = 1
LEFT JOIN match_mboard m
    ON m.danawa_product_id = p.product_id AND m.match_confidence IN ('high','medium')
LEFT JOIN opendb_mboard o ON o.opendb_id = m.opendb_id
LEFT JOIN danawa_spec_summary mem_capacity_spec
    ON mem_capacity_spec.category='mboard' AND mem_capacity_spec.product_id=p.product_id AND mem_capacity_spec.spec_key='메모리 용량'
LEFT JOIN danawa_spec_summary sata3_spec
    ON sata3_spec.category='mboard' AND sata3_spec.product_id=p.product_id AND sata3_spec.spec_key='SATA3'
LEFT JOIN danawa_spec_summary m2_spec
    ON m2_spec.category='mboard' AND m2_spec.product_id=p.product_id AND m2_spec.spec_key='M.2'
LEFT JOIN danawa_spec_summary m2_conn_spec
    ON m2_conn_spec.category='mboard' AND m2_conn_spec.product_id=p.product_id AND m2_conn_spec.spec_key='M.2 연결'
LEFT JOIN danawa_spec_summary pcie_ver_spec
    ON pcie_ver_spec.category='mboard' AND pcie_ver_spec.product_id=p.product_id AND pcie_ver_spec.spec_key='PCIe버전'
LEFT JOIN danawa_spec_summary pcie_x16_spec
    ON pcie_x16_spec.category='mboard' AND pcie_x16_spec.product_id=p.product_id AND pcie_x16_spec.spec_key='PCIex16'
LEFT JOIN danawa_spec_summary lan_chipset_spec
    ON lan_chipset_spec.category='mboard' AND lan_chipset_spec.product_id=p.product_id AND lan_chipset_spec.spec_key='유선랜 칩셋'
LEFT JOIN danawa_spec_summary audio_chipset_spec
    ON audio_chipset_spec.category='mboard' AND audio_chipset_spec.product_id=p.product_id AND audio_chipset_spec.spec_key='오디오 칩셋'
LEFT JOIN danawa_spec_summary usb_a_spec
    ON usb_a_spec.category='mboard' AND usb_a_spec.product_id=p.product_id AND usb_a_spec.spec_key='USB A타입'
LEFT JOIN danawa_spec_summary usb_c_spec
    ON usb_c_spec.category='mboard' AND usb_c_spec.product_id=p.product_id AND usb_c_spec.spec_key='USB C타입'
LEFT JOIN danawa_spec_summary fan_header_spec
    ON fan_header_spec.category='mboard' AND fan_header_spec.product_id=p.product_id AND fan_header_spec.spec_key='팬 헤더'
LEFT JOIN danawa_spec_summary vrm_spec
    ON vrm_spec.category='mboard' AND vrm_spec.product_id=p.product_id AND vrm_spec.spec_key='전원부'
WHERE p.name NOT LIKE '%중고%';
-- 신품 조립 PC 추천 목적상 중고 상품 제외

-- 사용 예시:
-- SELECT * FROM v_mboard_full WHERE socket = 'AM5';
-- SELECT * FROM v_mboard_full WHERE danawa_name LIKE '%B850%' ORDER BY latest_price ASC;
