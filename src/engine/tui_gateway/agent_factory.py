"""TUI agent_factory seam: the agent build itself lives in ``agent.agent_factory``.

This module used to carry byte-for-byte copies of 34 engine helpers (config reads, toolsets,
model routing, reasoning/service tier, system prompt), so a fix on one side silently missed the
other. The copies are gone: the engine's implementation is imported once and only what is
genuinely gateway-specific stays here — ``_make_agent`` (transport state: session lookup,
callbacks, session DB) and the four session-display helpers that read ``_sessions`` by sid.

Registration publishes the imported helpers onto the server namespace too: the other split
modules resolve them as bare names through ``method_ctx.bind_module``.
"""

from __future__ import annotations

import os

from utils import is_truthy_value

from agent import agent_factory as _agent_factory
from agent.agent_factory import (
    _MOUSE_TRACKING_ALIASES,
    _TOOL_LIFECYCLE_UI_TOOLS,
    _TOOL_PROGRESS_MODES,
    _coerce_statusbar,
    _config_model_target,
    _display_mouse_tracking,
    _env_model_seed,
    _gui_surface_toolsets,
    _is_routable_provider,
    _load_approval_mode,
    _load_disabled_toolsets,
    _load_enabled_toolsets,
    _load_memory_notifications,
    _load_provider_routing,
    _load_reasoning_config,
    _load_service_tier,
    _load_show_reasoning,
    _load_tool_progress_mode,
    _overrides_have_routable_provider,
    _parse_model_config,
    _persist_live_session_runtime,
    _rederive_per_model_route,
    _resolve_agent_model_runtime,
    _resolve_agent_platform,
    _resolve_explicit_toolsets,
    _resolve_model,
    _resolve_runtime_with_fallback,
    _resolve_session_platform,
    _resolve_session_source,
    _resolve_startup_runtime,
    _row_follows_profile,
    _runtime_model_config,
    _startup_system_prompt,
    _stored_session_runtime_overrides,
    _tool_lifecycle_required_for_ui,
    _tui_notice,
    _with_session_toolsets,
)

from .method_ctx import bind_module

#: 与 agent.agent_factory 同一份实现、但要按原名出现在 server 命名空间里的辅助函数。
_SHARED_HELPERS = (
    "_env_model_seed", "_resolve_model", "_resolve_session_platform", "_resolve_session_source",
    "_resolve_agent_platform", "_config_model_target", "_resolve_startup_runtime",
    "_is_routable_provider", "_overrides_have_routable_provider", "_parse_model_config",
    "_row_follows_profile", "_stored_session_runtime_overrides", "_runtime_model_config",
    "_persist_live_session_runtime", "_load_approval_mode", "_coerce_statusbar",
    "_display_mouse_tracking", "_load_reasoning_config", "_load_service_tier",
    "_load_provider_routing", "_load_show_reasoning", "_load_memory_notifications",
    "_load_tool_progress_mode", "_gui_surface_toolsets", "_with_session_toolsets", "_tui_notice",
    "_resolve_explicit_toolsets", "_load_enabled_toolsets", "_load_disabled_toolsets",
    "_tool_lifecycle_required_for_ui", "_resolve_runtime_with_fallback",
    "_resolve_agent_model_runtime", "_rederive_per_model_route", "_startup_system_prompt",
)


def _session_tool_progress_mode(sid: str) -> str:
    return str(_sessions.get(sid, {}).get("tool_progress_mode", "all") or "all")


def _session_verbose(sid: str) -> bool:
    return _session_tool_progress_mode(sid) == "verbose"


def _session_show_reasoning(sid: str) -> bool:
    """Session display flag. Missing means the config default, not hidden."""
    session = _sessions.get(sid) or {}
    if "show_reasoning" in session:
        return bool(session["show_reasoning"])
    return _load_show_reasoning()


def _tool_progress_enabled(sid: str) -> bool:
    return _session_tool_progress_mode(sid) != "off"


def _make_agent(
    sid: str, key: str, session_id: str | None = None, session_db=None,
    model_override: dict | str | None = None, provider_override: str | None = None,
    reasoning_config_override: dict | None = None, service_tier_override: str | None = None,
    platform_override: str | None = None, context_cwd_is_launch_artifact: bool | None = None,
    cwd_override: str | None = None, auth_user_id: str | None = None):
    """Gateway front end of ``agent.agent_factory.build_agent``; only transport state lives here."""
    from agent.agent_factory import build_agent
    with _sessions_lock:
        session = _sessions.get(sid)
    platform = _resolve_agent_platform(platform_override)
    return build_agent(
        key, session_id=session_id, session_db=session_db if session_db is not None else _get_db(),
        enabled_toolsets=_load_enabled_toolsets(platform), callbacks=_agent_cbs(sid), session=session,
        model_override=model_override, provider_override=provider_override,
        reasoning_config_override=reasoning_config_override, service_tier_override=service_tier_override,
        platform_override=platform, context_cwd_is_launch_artifact=context_cwd_is_launch_artifact,
        cwd_override=cwd_override, auth_user_id=auth_user_id,
        pass_session_id=is_truthy_value(os.environ.get("NOESIA_TUI_PASS_SESSION_ID")))


def register(server):
    bind_module(globals(), server, skip={"_SHARED_HELPERS"})
    namespace = vars(server)
    for name in _SHARED_HELPERS:
        namespace.setdefault(name, getattr(_agent_factory, name))
