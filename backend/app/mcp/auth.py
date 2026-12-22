"""Bearer JWT TokenVerifier for the official MCP Python SDK.

Reuses the existing ``decode_access_token`` security implementation and
verifies that the backing user exists and is active in PostgreSQL via a
request-scoped database session. Never logs raw bearer tokens or secrets.
"""

from __future__ import annotations

import anyio
from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.core.exceptions import AuthenticationError
from app.core.security import decode_access_token
from app.mcp.dependencies import open_mcp_db_session
from app.repositories.user_repository import UserRepository


class GenieTokenVerifier(TokenVerifier):
    """Verifies Genie bearer JWTs for both regular and evaluation users."""

    def _verify_sync(self, token: str) -> AccessToken | None:
        if not token or not token.strip():
            return None
        try:
            claims = decode_access_token(token.strip())
        except AuthenticationError:
            return None

        with open_mcp_db_session() as db:
            user = UserRepository(db).get_by_id(claims.user_id, include_profile=False)
            if user is None or not user.is_active:
                return None

        return AccessToken(
            token=token.strip(),
            client_id=str(claims.user_id),
            scopes=["genie"],
            expires_at=int(claims.expires_at.timestamp()),
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify bearer token without blocking the asyncio event loop."""
        return await anyio.to_thread.run_sync(self._verify_sync, token)
