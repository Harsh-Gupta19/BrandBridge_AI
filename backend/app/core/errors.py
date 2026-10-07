"""DomainError hierarchy and its HTTP mapping.

Planned contents:
- DomainError base plus ValidationError, AuthError, ForbiddenError, NotFoundError, ConflictError
- One mapping from each error type to an HTTP status
- Common error body: {code, message, details, correlation_id}

Layer rule: only this module maps errors to HTTP status codes.
"""
