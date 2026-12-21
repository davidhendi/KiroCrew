"""Tool declarations of the ``desktop_sessions`` domain of ``kirocrew-core``.

The desktop agent's chat reads the person's sessions and opens a session or a place in
the app through these three tools. The gateway gives them to that chat alone, through
the session's tool policy (``GET /api/session-tool-policy`` answers ``desktop_tools``, and
``mcp_shared_listing.within_policy`` adds them to the list). No other session lists
them, so :func:`advertised` names nothing. They read and open the
sessions the person's sidebar lists; the chat keeps every tool a plain chat has, and
``search_chat_history`` finds a closed chat.

The handlers are in :mod:`kiro_crew.mcp_tools.desktop_sessions`, which reads every name
here as its own. This module imports none of them (see the package docstring).
"""

from __future__ import annotations

from typing import Any, Final

OVERVIEW_TOOL: Final = "sessions_overview"
FIND_TOOL: Final = "sessions_find"
OPEN_TOOL: Final = "open_in_app"

#: How a spoken line names a session the sidebar shows as untitled.
NO_TITLE_WORDS: Final = "an untitled session"

#: Every tool of the domain, in the order a desktop chat lists them.
TOOL_NAMES: Final = (OVERVIEW_TOOL, FIND_TOOL, OPEN_TOOL)

#: The shortest and longest query ``sessions_find`` takes. One Chinese character can be
#: a whole word.
QUERY_MIN_CHARS: Final = 1
QUERY_MAX_CHARS: Final = 200
#: The longest ``open_in_app`` target: ``session:`` and the longest slot key
#: (``slot_buffers.MAX_SLOT_KEY_CHARS``) fit in it.
TARGET_MAX_CHARS: Final = 257

_ROUTING = (
    "For any question about the person's open Kiro Crew sessions, or to show them a "
    "session or a place in Kiro Crew, use sessions_overview, sessions_find and "
    "open_in_app, never the computer_* tools on the Kiro Crew window. For a closed or "
    "older chat use search_chat_history."
)


def schemas() -> list[dict[str, Any]]:
    """The three tools, as a desktop agent chat lists them."""
    return [
        {
            "name": OVERVIEW_TOOL,
            "description": (
                "List the person's open Kiro Crew sessions as their sidebar shows them: "
                "title (empty, with `untitled` true, for one the sidebar shows as untitled), "
                "state (running, waiting for you, interrupted, idle), last activity, "
                "the saved one-line summary, folder and tags, newest first. Of more than 50 it "
                "names 50, the ones that wait for the person first, and `more` counts the rest. "
                "Reply with the result's `say` line, in its order: the count, the sessions "
                "that wait for the person by name, and last the count of the private and app "
                "sessions this tool does not read. Keep each part. Put each "
                "title in quotes. When you name several sessions, put each on its own line with a blank line between them, or the "
                "panel runs them together. " + _ROUTING
            ),
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": FIND_TOOL,
            "description": (
                "Find the person's open session that matches what they remember about it "
                "(words of its title, its summary, folder or tags, or what was said in "
                "it). Answers the 5 best matches, best first. A `reason`, a whole sentence, "
                "says what matched when the title does not show it. To take the person to the best match, call open_in_app with "
                "its `slot` as `session:<slot>`. `more` counts the matches it leaves out. "
                "Follow a `hint` in the answer before you say there is no such chat. " + _ROUTING
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": QUERY_MIN_CHARS,
                        "maxLength": QUERY_MAX_CHARS,
                        "description": "What the person remembers, in their words and language.",
                    }
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
        {
            "name": OPEN_TOOL,
            "description": (
                "Bring the Kiro Crew main window forward on a session or a place in the "
                "app. It only navigates: it sends nothing to a session and changes no "
                "setting. `session:<slot>` opens a session from sessions_overview or "
                "sessions_find, not a closed chat; `location:<id>` opens a dashboard location id that "
                'find_ui answered. Refused while the person has paused or stopped you. Answers `Opened "<title>".` or why it could not. '
                + _ROUTING
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "maxLength": TARGET_MAX_CHARS,
                        "description": "`session:<slot>` or `location:<id>`.",
                    }
                },
                "required": ["target"],
                "additionalProperties": False,
            },
        },
    ]


def advertised() -> list[dict[str, Any]]:
    """Nothing: the full list of every session leaves the tools out."""
    return []
