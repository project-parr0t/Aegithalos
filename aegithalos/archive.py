"""One opt-in Internet Archive software search. Only public metadata is read."""

import json
import re
from contextlib import closing
from http.client import HTTPException, HTTPSConnection, HTTPResponse
from pathlib import Path
from time import monotonic
from urllib.parse import urlencode

_ROWS = 25
_MAX_BYTES = 256 * 1024
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


def _path(query: str, page: int) -> str:
    if not isinstance(query, str) or not query.strip() or len(query) > 200 or not query.isprintable():
        raise ValueError("검색어는 공백만으로 구성할 수 없으며 인쇄 가능한 1~200자여야 합니다.")
    if type(page) is not int or page < 1:
        raise ValueError("페이지는 1 이상의 정수여야 합니다.")
    # Quote the phrase for the search parser before encoding the HTTP parameters.
    phrase = query.strip().replace("\\", "\\\\").replace('"', '\\"')
    params = [
        ("q", f'mediatype:software AND (title:"{phrase}" OR subject:"{phrase}")'),
        ("fl[]", "identifier"), ("fl[]", "title"), ("sort[]", "identifier asc"),
        ("rows", _ROWS), ("page", page), ("output", "json"),
    ]
    return "/advancedsearch.php?" + urlencode(params)


def _read(response: HTTPResponse, deadline: float) -> bytes:
    if response.status != 200:
        raise OSError(f"Internet Archive 검색 실패 (HTTP {response.status})")
    if response.headers.get_content_type() != "application/json":
        raise ValueError("Internet Archive 응답이 JSON 형식이 아닙니다.")
    data = bytearray()
    while len(data) <= _MAX_BYTES:
        chunk = response.read1(_MAX_BYTES + 1 - len(data))
        if monotonic() > deadline:
            raise TimeoutError("Internet Archive 검색 시간이 초과되었습니다.")
        if not chunk:
            if response.length:
                raise OSError("Internet Archive 응답이 중간에 끊겼습니다.")
            return bytes(data)
        data.extend(chunk)
    raise ValueError("Internet Archive 응답이 256 KiB를 초과했습니다.")


def _unique_fields(pairs: list[tuple]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("중복된 JSON 필드가 있습니다.")
    return fields


def _invalid_number(value: str) -> None:
    raise ValueError(value)


def _catalog(data: bytes) -> bytes:
    try:
        result = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields,
                            parse_constant=_invalid_number)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Internet Archive 검색 JSON이 올바르지 않습니다.") from exc
    if not isinstance(result, dict) or "error" in result:
        raise ValueError("Internet Archive 검색에 실패했습니다.")
    header = result.get("responseHeader", {})
    if not isinstance(header, dict) or header.get("status", 0) != 0:
        raise ValueError("Internet Archive 검색 상태가 올바르지 않습니다.")
    response = result.get("response")
    docs = response.get("docs") if isinstance(response, dict) else None
    if not isinstance(docs, list) or len(docs) > _ROWS:
        raise ValueError("Internet Archive 검색 목록이 올바르지 않습니다.")

    lines = bytearray()
    for doc in docs:
        identifier = doc.get("identifier") if isinstance(doc, dict) else None
        if not isinstance(identifier, str) or not _ID.fullmatch(identifier):
            raise ValueError("Internet Archive 항목 식별자가 올바르지 않습니다.")
        title = doc.get("title")
        if not isinstance(title, str) or not title.strip():
            title = identifier
        item = {"title": title, "url": f"https://archive.org/details/{identifier}"}
        line = json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(line) > 64 * 1024:
            raise ValueError("색인 한 줄이 64 KiB를 초과했습니다.")
        lines.extend(line + b"\n")
    return bytes(lines)


def search(query: str, page: int, output: Path) -> None:
    """Write one validated page as a new UTF-8 JSONL catalog without fetching any items."""
    path = _path(query, page)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    deadline = monotonic() + 20
    try:
        with closing(HTTPSConnection("archive.org", timeout=8)) as conn:
            conn.request("GET", path, headers={"Accept": "application/json"})
            with conn.getresponse() as response:
                data = _read(response, deadline)
    except HTTPException as exc:
        raise OSError("Internet Archive HTTP 응답을 읽을 수 없습니다.") from exc

    lines = _catalog(data)
    output.parent.mkdir(parents=True, exist_ok=True)
    stream = output.open("xb")
    try:
        with stream:
            stream.write(lines)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
