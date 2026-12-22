"""Per-user application authorization for client and segment scoped work."""

from Application.security.authorization.service import (
 AuthorizationService,
 effective_client_ids,
 filter_clients,
 require_client_access,
)

__all__ = [
 "AuthorizationService",
 "effective_client_ids",
 "filter_clients",
 "require_client_access",
]
