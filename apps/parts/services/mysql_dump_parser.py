# -*- coding: utf-8 -*-
"""
MySQL 덤프(CREATE TABLE + INSERT INTO ... VALUES (...), (...), ...;)를
SQL 엔진 없이 직접 파싱해서 파이썬 dict 리스트로 뽑아낸다.

SQLite로 우회 실행해봤는데 JSON 컬럼 안에 세미콜론/따옴표가 섞여있어서
문장 경계를 잘못 나누는 문제가 있었다 — 그래서 따옴표 중첩을 제대로
추적하는 상태기계(state machine)로 직접 토큰화한다.

*** 확장(2026.07, 실사용자가 제공한 두 번째 데이터셋 — 진짜 mysqldump 결과물):
opendb 계열 덤프는 손으로 짠 듯한 단순 CREATE TABLE(백틱 없음, INSERT에
컬럼 목록 명시)이었는데, 실제 mysqldump.exe가 뽑은 파일(cpu_products 등)은
- 테이블/컬럼명이 백틱(`)으로 감싸져 있고
- CREATE TABLE에 ENGINE=/DEFAULT/KEY 같은 부가 구문이 붙고
- INSERT INTO table VALUES (...) 처럼 컬럼 목록이 아예 생략되는 경우가 있다
  (전체 컬럼을 테이블 정의 순서 그대로 넣을 때 mysqldump가 기본으로 이렇게 씀)
세 가지 다 처리하도록 확장했다. ***
"""
import re
import json


def extract_create_table_columns(sql_text: str, table_name: str) -> list[str]:
    """CREATE TABLE table_name (...) 블록에서 컬럼명 목록을 순서대로 뽑는다.
    백틱 유무, ENGINE= 등 부가 구문 유무 둘 다 지원한다."""
    m = re.search(
        rf"CREATE TABLE `?{re.escape(table_name)}`?\s*\((.*?)\n\)(?:\s*ENGINE|;)",
        sql_text, re.DOTALL,
    )
    if not m:
        return []
    body = m.group(1)
    columns = []
    depth = 0
    current = ""
    lines = []
    # 컬럼 정의 안에 콤마가 포함된 타입(예: decimal(10,2))이 있을 수 있어 괄호 깊이를 추적한다.
    for ch in body:
        if ch == "(":
            depth += 1
            current += ch
        elif ch == ")":
            depth -= 1
            current += ch
        elif ch == "," and depth == 0:
            lines.append(current)
            current = ""
        else:
            current += ch
    if current.strip():
        lines.append(current)

    for line in lines:
        line = line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith(("PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "KEY ", "INDEX", "CONSTRAINT")):
            continue
        # 백틱으로 감싸진 컬럼명(`col_name`) 또는 백틱 없는 col_name 둘 다 지원.
        col_match = re.match(r"`([^`]+)`|(\S+)", line)
        if not col_match:
            continue
        col_name = col_match.group(1) or col_match.group(2)
        columns.append(col_name.strip("`"))
    return columns


def _tokenize_value_tuple_typed(text: str, start: int) -> tuple[list, int]:
    """
    위 함수와 같은데, 문자열 리터럴이었는지(따옴표로 감쌌는지) vs 숫자/NULL이었는지
    구분해서 값을 반환한다(문자열이면 str, 숫자면 그대로 문자열로 두고 호출부가 변환).
    """
    assert text[start] == "("
    i = start + 1
    values = []
    buf = ""
    in_string = False
    was_string = False
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == "'" and i + 1 < len(text) and text[i + 1] == "'":
                buf += "'"
                i += 2
                continue
            if ch == "'":
                in_string = False
                i += 1
                continue
            buf += ch
            i += 1
            continue
        else:
            if ch == "'":
                in_string = True
                was_string = True
                i += 1
                continue
            if ch in ",)":
                token = buf.strip()
                if was_string:
                    values.append(token)
                elif token.upper() == "NULL" or token == "":
                    values.append(None)
                else:
                    values.append(token)
                buf = ""
                was_string = False
                if ch == ")":
                    i += 1
                    return values, i
                i += 1
                continue
            buf += ch
            i += 1
    raise ValueError("튜플이 닫히지 않음(파일이 잘렸을 가능성)")


def extract_insert_rows(sql_text: str, table_name: str, columns: list[str]):
    """
    INSERT INTO table_name [(...)] VALUES (...), (...), ... ; 블록을 전부 찾아서
    각 행을 {컬럼명: 값} dict로 만들어 순서대로 yield한다. 백틱 유무, 컬럼 목록
    생략(전체 컬럼을 테이블 정의 순서 그대로 넣는 mysqldump 기본 방식) 둘 다 지원.
    """
    pattern = re.compile(
        rf"INSERT INTO `?{re.escape(table_name)}`?\s*(?:\(([^)]*)\)\s*)?VALUES\s*\n?", re.IGNORECASE,
    )
    for m in pattern.finditer(sql_text):
        # 컬럼 목록이 명시돼 있으면 그걸 우선 쓰고(다른 순서일 수 있으므로),
        # 없으면 CREATE TABLE에서 뽑아둔 전체 컬럼 순서를 그대로 쓴다.
        explicit_cols = m.group(1)
        row_columns = (
            [c.strip(" `") for c in explicit_cols.split(",")] if explicit_cols else columns
        )
        pos = m.end()
        while pos < len(sql_text) and sql_text[pos] in " \n\t":
            pos += 1
        while pos < len(sql_text) and sql_text[pos] == "(":
            values, pos = _tokenize_value_tuple_typed(sql_text, pos)
            row = dict(zip(row_columns, values))
            yield row
            while pos < len(sql_text) and sql_text[pos] in " \n\t":
                pos += 1
            if pos < len(sql_text) and sql_text[pos] == ",":
                pos += 1
                while pos < len(sql_text) and sql_text[pos] in " \n\t":
                    pos += 1
            elif pos < len(sql_text) and sql_text[pos] == ";":
                break
            else:
                break
