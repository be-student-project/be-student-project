from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ManualSection:
    """
    In-memory representation of a manual section.
    """
    id: str
    title: str
    audience: str
    tags: List[str]
    scenario_tags: List[str]
    body: str
    raw: Dict[str, Any]


class ManualIndex:
    """
    Lazy-loading index over a JSON machine manual.

    The index provides:
    - Listing of sections with optional coarse filters.
    - Lookup of a full section by id.
    - Simple text search with scoring and snippets.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._loaded = False
        self._metadata: Dict[str, Any] = {}
        self._sections: List[ManualSection] = []
        self._by_id: Dict[str, ManualSection] = {}

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with open(self.path, "r", encoding="utf-8") as f:
            obj = json.load(f)

        raw_sections = obj.get("sections", [])
        sections: List[ManualSection] = []
        by_id: Dict[str, ManualSection] = {}

        for rs in raw_sections:
            sid = str(rs.get("id", "")).strip()
            if not sid:
                continue
            sec = ManualSection(
                id=sid,
                title=str(rs.get("title", "")).strip(),
                audience=str(rs.get("audience", "")).strip(),
                tags=[str(t) for t in rs.get("tags", [])],
                scenario_tags=[str(t) for t in rs.get("scenario_tags", [])],
                body=str(rs.get("body", "")),
                raw=rs,
            )
            sections.append(sec)
            by_id[sid] = sec

        self._metadata = obj.get("metadata", {})
        self._sections = sections
        self._by_id = by_id
        self._loaded = True

    def list_sections(
        self,
        scenario_tag: Optional[str] = None,
        audience: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        out: List[Dict[str, Any]] = []
        scen = scenario_tag.strip() if scenario_tag else None
        aud = audience.strip() if audience else None
        tg = tag.strip() if tag else None

        for sec in self._sections:
            if scen and scen not in sec.scenario_tags:
                continue
            if aud and sec.audience != aud:
                continue
            if tg and tg not in sec.tags:
                continue

            out.append(
                {
                    "id": sec.id,
                    "title": sec.title,
                    "audience": sec.audience,
                    "tags": sec.tags,
                    "scenario_tags": sec.scenario_tags,
                }
            )
        return out

    def get_section(self, section_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_loaded()
        sec = self._by_id.get(section_id)
        if not sec:
            return None
        return sec.raw

    def search(
        self,
        query: str,
        scenario_tag: Optional[str] = None,
        max_results: int = 5,
    ) -> List[Dict[str, Any]]:
        self._ensure_loaded()
        text = query.strip().lower()
        if not text:
            return []

        parts = [p for p in re.split(r"\s+", text) if p]
        if not parts:
            return []

        scen = scenario_tag.strip() if scenario_tag else None
        results: List[Tuple[ManualSection, float]] = []

        for sec in self._sections:
            if scen and scen not in sec.scenario_tags:
                continue

            haystack_chunks: List[str] = [
                sec.title,
                sec.body,
                " ".join(sec.tags),
                " ".join(sec.scenario_tags),
            ]
            raw = sec.raw
            for key in ("signals_of_interest", "recommended_checks", "recommended_actions"):
                vals = raw.get(key) or []
                if isinstance(vals, list):
                    haystack_chunks.append(" ".join(str(v) for v in vals))

            haystack = " ".join(haystack_chunks).lower()
            score = 0.0
            for term in parts:
                if term in haystack:
                    score += haystack.count(term)

            if score <= 0.0:
                continue
            results.append((sec, score))

        results.sort(key=lambda t: t[1], reverse=True)
        trimmed = results[: max_results]

        out: List[Dict[str, Any]] = []
        for sec, score in trimmed:
            snippet = sec.body.strip().replace("\n", " ")
            if len(snippet) > 220:
                snippet = snippet[:200].rstrip() + "…"
            out.append(
                {
                    "id": sec.id,
                    "title": sec.title,
                    "score": float(score),
                    "snippet": snippet,
                }
            )
        return out


_MANUAL_PATH = os.getenv("MCP_MANUAL_PATH", "/app/manual/manual.json")
_MANUAL_INDEX = ManualIndex(_MANUAL_PATH)


def register(tools: Dict[str, Any], ToolSpec: Any) -> None:
    """
    Register manual-related tools in the given tools registry.

    Tools:
      - manual_list_sections
      - manual_get_section
      - manual_search
    """

    list_input_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "scenario_tag": {"type": "string"},
            "audience": {"type": "string"},
            "tag": {"type": "string"},
        },
    }

    list_output_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "sections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "id": {"type": "string"},
                        "title": {"type": "string"},
                        "audience": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "scenario_tags": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["id", "title"],
                },
            }
        },
        "required": ["sections"],
    }

    async def _manual_list_sections_handler(args: Dict[str, Any]) -> Dict[str, Any]:
        scenario_tag = args.get("scenario_tag")
        audience = args.get("audience")
        tag = args.get("tag")

        try:
            sections = _MANUAL_INDEX.list_sections(
                scenario_tag=scenario_tag,
                audience=audience,
                tag=tag,
            )
        except FileNotFoundError:
            msg = f"Manual file not found at {_MANUAL_PATH}"
            return {
                "content": [{"type": "text", "text": msg}],
                "isError": True,
            }

        text = f"Found {len(sections)} manual section(s) matching the filter."
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": {"sections": sections},
        }

    get_input_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string"},
        },
        "required": ["id"],
    }

    get_output_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "section": {"type": "object"},
        },
        "required": ["section"],
    }

    async def _manual_get_section_handler(args: Dict[str, Any]) -> Dict[str, Any]:
        section_id = str(args["id"])
        try:
            sec = _MANUAL_INDEX.get_section(section_id)
        except FileNotFoundError:
            msg = f"Manual file not found at {_MANUAL_PATH}"
            return {
                "content": [{"type": "text", "text": msg}],
                "isError": True,
            }

        if not sec:
            msg = f"Manual section '{section_id}' not found."
            return {
                "content": [{"type": "text", "text": msg}],
                "isError": True,
            }

        return {
            "content": [
                {
                    "type": "text",
                    "text": f"Manual section '{sec.get('title', section_id)}' loaded.",
                }
            ],
            "structuredContent": {"section": sec},
        }

    search_input_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "query": {"type": "string"},
            "scenario_tag": {"type": "string"},
            "max_results": {
                "type": "integer",
                "minimum": 1,
                "maximum": 10,
            },
        },
        "required": ["query"],
    }

    search_output_schema: Dict[str, Any] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "matches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "id": {"type": "string"},
                        "title": {"type": "string"},
                        "score": {"type": "number"},
                        "snippet": {"type": "string"},
                    },
                    "required": ["id", "title", "score", "snippet"],
                },
            }
        },
        "required": ["matches"],
    }

    async def _manual_search_handler(args: Dict[str, Any]) -> Dict[str, Any]:
        query = str(args["query"])
        scenario_tag = args.get("scenario_tag")
        max_results = int(args.get("max_results") or 5)

        try:
            matches = _MANUAL_INDEX.search(
                query=query,
                scenario_tag=scenario_tag,
                max_results=max_results,
            )
        except FileNotFoundError:
            msg = f"Manual file not found at {_MANUAL_PATH}"
            return {
                "content": [{"type": "text", "text": msg}],
                "isError": True,
            }

        if not matches:
            msg = "No relevant manual sections found for the given query."
        else:
            msg = f"Found {len(matches)} relevant manual section(s) for the query."

        return {
            "content": [{"type": "text", "text": msg}],
            "structuredContent": {"matches": matches},
        }

    tools["manual_list_sections"] = ToolSpec(
        name="manual_list_sections",
        title="Manual: List Sections",
        description="List available manual sections with optional filters by scenario tag, audience or tag.",
        input_schema=list_input_schema,
        output_schema=list_output_schema,
        handler=_manual_list_sections_handler,
    )

    tools["manual_get_section"] = ToolSpec(
        name="manual_get_section",
        title="Manual: Get Section",
        description="Return a full manual section by id for detailed reading.",
        input_schema=get_input_schema,
        output_schema=get_output_schema,
        handler=_manual_get_section_handler,
    )

    tools["manual_search"] = ToolSpec(
        name="manual_search",
        title="Manual: Search",
        description="Search the machine manual for relevant sections based on a free-text query.",
        input_schema=search_input_schema,
        output_schema=search_output_schema,
        handler=_manual_search_handler,
    )
