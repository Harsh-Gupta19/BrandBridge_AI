"""Campaign service: CRUD, parse-brief, confirm requirements, publish.

Planned contents:
- create / update / list / get
- parse_brief (LLM draft, never writes requirements)
- confirm_requirements
- publish

Layer rule: services coordinate repositories and own transactions; no raw SQL or FastAPI imports.
"""
