"""Chat/terminal WebSocket plumbing: PTY registry, WS client/origin/auth gates,
console executor pool.
"""

import atexit
import concurrent.futures
import hmac
import threading
from typing import Optional

from fastapi import Request, WebSocket

from noesia_cli.pty_session import PtySessionRegistry
from noesia_cli.web_server_boundary import _LOOPBACK_HOSTS

_PTY_READ_CHUNK_TIMEOUT = 0.2
PTY_REGISTRY = PtySessionRegistry(
    ttl=30 * 60, max_sessions=16, buffer_cap=1 * 1024 * 1024, read_timeout=_PTY_READ_CHUNK_TIMEOUT)


def _ws_client_reason(ws: WebSocket) -> Optional[str]:
    """Return a rejection reason token for the peer IP, or None when allowed
    (:func:`noesia_cli.web_server_boundary.ws_client_reason` on the dashboard app state)."""
    from noesia_cli.web_server import app
    from noesia_cli.web_server_boundary import ws_client_reason
    return ws_client_reason(ws, app.state)


def _ws_client_is_allowed(ws: WebSocket) -> bool:
    """True when the peer IP passes :func:`_ws_client_reason`."""
    return _ws_client_reason(ws) is None


def _ws_host_origin_reason(ws: WebSocket) -> Optional[str]:
    """Return ``host_mismatch …`` / ``origin_mismatch …``, or None when allowed
    (:func:`noesia_cli.web_server_boundary.ws_host_origin_reason` on the dashboard app state)."""
    from noesia_cli.web_server import app
    from noesia_cli.web_server_boundary import ws_host_origin_reason
    return ws_host_origin_reason(ws, app.state)


def _ws_host_origin_is_allowed(ws: WebSocket) -> bool:
    """True when the upgrade passes the dashboard Host/Origin guard."""
    return _ws_host_origin_reason(ws) is None


def _ws_request_is_allowed(ws: WebSocket) -> bool:
    """Return True when the WebSocket upgrade matches dashboard boundaries."""
    return _ws_host_origin_is_allowed(ws) and _ws_client_is_allowed(ws)


from noesia_cli.web_server_boundary import (
    _GATEWAY_WS_PROTOCOL,
    _GATEWAY_WS_TICKET_PROTOCOL_PREFIX,
    _gateway_ws_ticket_from_subprotocol,
)


def _ws_request_view(ws: WebSocket) -> Request:
    """A ``Request`` facade over a ``WebSocket`` for the auth helpers.

    ``_verify_access_token`` only touches ``request.headers`` (X-Forwarded-For
    via ``client_ip``) and ``request.client`` on this path (``audit=False``,
    no cookie/redirect work), so a lightweight duck-typed stand-in avoids
    constructing a real ASGI request inside the upgrade. ``scan_session_providers``
    itself never sees the request — only the provider callbacks do.
    """
    from fastapi import Request

    return Request({
        "type": "http",
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1"))
                    for k, v in getattr(ws.headers, "items", dict)()],
        "client": (ws.client.host, 0) if ws.client else None,
        "server": None,
        "scheme": "ws",
        "method": "GET",
        "path": ws.url.path,
        "query_string": b"",
        "root_path": "",
    })


def _ws_auth_reason(ws: WebSocket) -> tuple[Optional[str], str]:
    """Validate WS-upgrade auth; return ``(reason, credential)``.

    ``reason`` is None when accepted, else a short token (``no_credential``,
    ``token_mismatch``, ``ticket_invalid``, ``internal_invalid``);
    ``credential`` names what was presented so the accept path can log *how*.

    Loopback / ``--insecure``: legacy ``?token=`` (constant-time compared).
    Gated: ``?ticket=`` (browser-minted, single-use, 30s TTL) or ``?internal=``
    (process-lifetime, multi-use, only for server-spawned WS clients so the PTY
    child can reconnect; never injected into the SPA), or ``?token=`` holding a
    user session access token (verified against the dashboard auth session
    providers — the same ``verify_session`` seam the native bearer REST leg
    uses — e.g. a token-mode Remote desktop connection). The legacy in-process
    ``_SESSION_TOKEN`` is rejected in gated mode: a leaked ``_SESSION_TOKEN``
    must not grant access.

    Either mode: a local Desktop (no static token) presents the private one-use
    ``X-Noesia-Gateway-Ticket`` grant its REST calls use (``authenticate_native_ws``).
    A socket that sends that header is judged by it alone: on a core socket
    (``/api/ws``, the audio streams) the grant is refused
    (``native_invalid``) even when a valid ``token`` query credential rides along.
    That is intended; only the plugin WebSocket gate accepts the grant.
    """
    from noesia_cli.dashboard_auth.native_http import HEADER, authenticate_native_ws
    from noesia_cli.web_server import _SESSION_TOKEN, app
    if HEADER in ws.headers:
        grant = authenticate_native_ws(ws)
        if grant is None:
            return "native_invalid", "native"
        ws._noesia_auth_identity = {"user_id": grant["subject"], "provider": "local"}
        return None, "native"
    auth_required = bool(getattr(app.state, "auth_required", False))
    if auth_required:
        # Lazy import — keeps this function importable in test harnesses
        # that don't bring in the dashboard_auth layer.
        from noesia_cli.dashboard_auth.audit import AuditEvent, audit_log
        from noesia_cli.dashboard_auth.ws_tickets import (
            TicketInvalid, consume_internal_credential, consume_ticket)

        def _reject(reason: str) -> None:
            audit_log(
                AuditEvent.WS_TICKET_REJECTED, reason=reason,
                ip=(ws.client.host if ws.client else ""), path=ws.url.path)

        def _stamp_identity(info) -> None:
            # Server-minted {user_id, provider} stamped onto the WS object is the
            # sole identity authority downstream (gateway transport / controller
            # registration); a client can never supply it through RPC params.
            # Only identity fields are carried — bookkeeping such as
            # ``minted_at`` is not part of the identity contract.
            ws._noesia_auth_identity = {
                "user_id": info.get("user_id"), "provider": info.get("provider")}
            if info.get("issuer"):
                ws._noesia_auth_identity["issuer"] = info["issuer"]

        internal = ws.query_params.get("internal", "")
        if internal:
            try:
                _stamp_identity(consume_internal_credential(internal))
                return None, "internal"
            except TicketInvalid as exc:
                _reject(f"internal: {exc}")
                return "internal_invalid", "internal"

        protocol_ticket, protocol_reason = _gateway_ws_ticket_from_subprotocol(ws)
        if protocol_reason == "invalid":
            return "ticket_invalid", "ticket-subprotocol"
        ticket = protocol_ticket or ws.query_params.get("ticket", "")
        if ticket:
            try:
                info = consume_ticket(ticket)
                if info.get("provider") == "bot-desktop":
                    # A display ticket admits one RFB bridge on /api/display/ws (a watch-only
                    # capability handed to a screen viewer); it must not double as a login here.
                    raise TicketInvalid("display ticket presented as a gateway login")
                _stamp_identity(info)
                if protocol_ticket:
                    # Select only the stable public protocol during accept. The
                    # ticket-bearing protocol is a credential and must never be
                    # reflected back to the browser or retained after admission.
                    ws._noesia_ws_subprotocol = _GATEWAY_WS_PROTOCOL
                    return None, "ticket-subprotocol"
                return None, "ticket"
            except TicketInvalid as exc:
                _reject(str(exc))
                return "ticket_invalid", "ticket"

        # A user session access token (``?token=``) is verified against the
        # dashboard auth session providers — the SAME ``verify_session`` seam
        # the native bearer REST leg uses (``_verify_access_token``). A
        # token-mode Remote desktop connection bakes its stored session token
        # into the WS URL (buildGatewayWsUrl), so before this leg existed the
        # only credentials gated mode accepted were browser-minted tickets and
        # the WS upgrade 403'd forever. The legacy in-process
        # ``_SESSION_TOKEN`` never reaches this check: gated mode falls
        # through to the explicit rejection below (leaked-constant safety),
        # and a provider-verified token is accepted on identity merit.
        token = ws.query_params.get("token", "")
        if token:
            from noesia_cli.dashboard_auth.base import ProviderError
            from noesia_cli.dashboard_auth.middleware import _verify_access_token

            try:
                session = _verify_access_token(
                    _ws_request_view(ws), access_token=token, audit=False)
            except ProviderError as exc:
                # All providers unreachable (IDP outage) — reject without
                # crashing the upgrade; the REST bearer leg answers 503, and
                # the WS accept path has no status channel, only close codes.
                _reject(f"session token verify unavailable: {exc}")
                return "token_unavailable", "token"
            if session is not None:
                _stamp_identity({
                    "user_id": getattr(session, "user_id", None),
                    "provider": getattr(session, "provider", None),
                })
                audit_log(
                    AuditEvent.TOKEN_AUTH_SUCCESS,
                    provider=getattr(session, "provider", None),
                    user_id=getattr(session, "user_id", None),
                    ip=(ws.client.host if ws.client else ""),
                    path=ws.url.path,
                )
                return None, "token"
            audit_log(
                AuditEvent.TOKEN_AUTH_FAILURE,
                reason="session_token_invalid",
                ip=(ws.client.host if ws.client else ""),
                path=ws.url.path,
            )
            return "token_invalid", "token"

        return "no_credential", "none"

    token = ws.query_params.get("token", "")
    if not token:
        return "no_credential", "none"
    if hmac.compare_digest(token.encode(), _SESSION_TOKEN.encode()):
        return None, "token"
    return "token_mismatch", "token"


def _ws_auth_ok(ws: WebSocket) -> bool:
    """True when the WS-upgrade credential is accepted. See _ws_auth_reason."""
    return _ws_auth_reason(ws)[0] is None


# On timeout asyncio cancels the awaitable but the console thread keeps running;
# a small dedicated pool caps the leak instead of exhausting the default pool.
_CONSOLE_EXECUTOR_MAX_WORKERS = 4
_console_executor: Optional[concurrent.futures.ThreadPoolExecutor] = None
_console_executor_lock = threading.Lock()


def _get_console_executor() -> concurrent.futures.ThreadPoolExecutor:
    """Lazily create the bounded console worker pool (once per process)."""
    global _console_executor
    if _console_executor is None:
        with _console_executor_lock:
            if _console_executor is None:
                _console_executor = concurrent.futures.ThreadPoolExecutor(
                    max_workers=_CONSOLE_EXECUTOR_MAX_WORKERS, thread_name_prefix="noesia-console")
                # Tear down on interpreter exit without waiting on in-flight
                # workers: a stuck 60s console command must not block shutdown.
                atexit.register(
                    lambda: _console_executor
                    and _console_executor.shutdown(wait=False, cancel_futures=True))
    return _console_executor
