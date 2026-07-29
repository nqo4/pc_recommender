-- 케이스 호환성 체크
-- v_case_full의 최대 허용 규격(GPU 길이/쿨러 높이/파워 길이/보드 폼팩터/라디에이터 지원)을
-- 각 부품 뷰의 실측값과 비교해서 "이 케이스에 몇 개나 들어가는지" 요약하는 뷰.
--
-- 전제조건: v_case_full, v_vga_full, v_cooler_full, v_power_full, v_mboard_full 전부 생성되어 있어야 함
--
-- 라디에이터 지원 규격 추출 로직:
--   danawa_spec_summary의 '전면'/'상단' 값이 "120mm x2", "120mm LED x2", "40mm x 4개" 등
--   형태가 제각각이지만, 공통적으로 [팬크기, 개수] 순서로 숫자 2개가 들어있음.
--   -> 첫 번째 숫자=팬 크기(mm), 두 번째 숫자=개수(없으면 1개로 간주)로 추출.
--   -> 120mm/140mm 팬만 라디에이터 장착 슬롯으로 보고 "크기 x 개수"를 라디에이터 지원 mm로 환산.
--     (80/92/200mm은 일반 케이스팬 자리라 라디에이터 장착에는 안 쓰임)
--
-- 참고 - 한계점:
--   - 보드 폼팩터는 v_case_full.supported_mb_form_factors_text가 다나와 실측 텍스트라
--     "ATX, M-ATX, ITX" 처럼 자유 텍스트로 들어있어서 LIKE로 비교함 (완전 정확한 매칭은 아님)
--   - 라디에이터 두께(radiator_size_mm은 지름만 반영, 실제 두께로 인한 간섭은 미반영)

USE danawa;

CREATE OR REPLACE VIEW v_case_compatibility_summary AS
SELECT
    c.product_id      AS case_product_id,
    c.danawa_name      AS case_name,
    c.latest_price      AS case_price,
    c.form_factor,
    c.max_video_card_length_mm,
    c.max_cpu_cooler_height_mm,
    c.psu_max_length,
    COALESCE(front_rad.mm, 0)  AS front_radiator_support_mm,
    COALESCE(top_rad.mm, 0)    AS top_radiator_support_mm,

    -- 호환 가능한 GPU 개수 (신품/게이밍용, 길이 조건 만족)
    (SELECT COUNT(*) FROM v_vga_full g
     WHERE g.card_length_mm IS NOT NULL
       AND c.max_video_card_length_mm IS NOT NULL
       AND g.card_length_mm <= c.max_video_card_length_mm
    ) AS compatible_gpu_count,

    -- 호환 가능한 공랭 쿨러 개수 (높이 조건 만족)
    (SELECT COUNT(*) FROM v_cooler_full k
     WHERE (k.water_cooled = 0 OR k.water_cooled IS NULL)
       AND k.height_mm IS NOT NULL
       AND c.max_cpu_cooler_height_mm IS NOT NULL
       AND k.height_mm <= c.max_cpu_cooler_height_mm
    ) AS compatible_air_cooler_count,

    -- 호환 가능한 수랭 쿨러 개수 (라디에이터가 전면 또는 상단 중 하나에는 들어가는지 체크)
    (SELECT COUNT(*) FROM v_cooler_full k
     WHERE k.water_cooled = 1
       AND k.radiator_size_mm IS NOT NULL
       AND k.radiator_size_mm <= GREATEST(COALESCE(front_rad.mm,0), COALESCE(top_rad.mm,0))
    ) AS compatible_water_cooler_count,

    -- 호환 가능한 파워 개수 (길이 조건 만족)
    (SELECT COUNT(*) FROM v_power_full pw
     WHERE pw.depth_mm IS NOT NULL
       AND c.psu_max_length IS NOT NULL
       AND pw.depth_mm <= CAST(REGEXP_SUBSTR(c.psu_max_length, '[0-9]+') AS UNSIGNED)
    ) AS compatible_psu_count,

    -- 지원 보드 폼팩터 텍스트 (자유 텍스트 비교용)
    c.supported_mb_form_factors_text

FROM v_case_full c
LEFT JOIN (
    SELECT product_id,
           MAX(CASE WHEN size IN (120,140) THEN size * cnt ELSE 0 END) AS mm
    FROM (
        SELECT product_id,
               CAST(REGEXP_SUBSTR(spec_value, '[0-9]+', 1, 1) AS UNSIGNED) AS size,
               CAST(COALESCE(REGEXP_SUBSTR(spec_value, '[0-9]+', 1, 2), '1') AS UNSIGNED) AS cnt
        FROM danawa_spec_summary
        WHERE category='case' AND spec_key='전면'
    ) t
    GROUP BY product_id
) front_rad ON front_rad.product_id = c.product_id
LEFT JOIN (
    SELECT product_id,
           MAX(CASE WHEN size IN (120,140) THEN size * cnt ELSE 0 END) AS mm
    FROM (
        SELECT product_id,
               CAST(REGEXP_SUBSTR(spec_value, '[0-9]+', 1, 1) AS UNSIGNED) AS size,
               CAST(COALESCE(REGEXP_SUBSTR(spec_value, '[0-9]+', 1, 2), '1') AS UNSIGNED) AS cnt
        FROM danawa_spec_summary
        WHERE category='case' AND spec_key='상단'
    ) t
    GROUP BY product_id
) top_rad ON top_rad.product_id = c.product_id;

-- 사용 예시 1: 특정 케이스 하나에 대해 호환 개수 확인
-- SELECT * FROM v_case_compatibility_summary WHERE case_name LIKE '%5000D%';

-- 사용 예시 2: 특정 GPU 하나가 어떤 케이스들에 들어가는지 역방향 조회
-- SELECT c.danawa_name, c.max_video_card_length_mm
-- FROM v_case_full c
-- JOIN v_vga_full g ON g.card_length_mm <= c.max_video_card_length_mm
-- WHERE g.danawa_name LIKE '%RTX 5090%';

-- 사용 예시 3: 특정 케이스 + 특정 수랭쿨러 조합이 실제로 맞는지 체크
-- SELECT * FROM v_case_compatibility_summary
-- WHERE case_product_id = 12345678 AND top_radiator_support_mm >= 360;
