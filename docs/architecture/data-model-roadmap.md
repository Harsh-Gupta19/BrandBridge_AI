# Data Model Roadmap

The database schema implements Build Manual §5.2 through `0009_wall`, then creator
setup (`0010_creator_setup`, adds `social_connections`) and brand setup and campaigns
(`0011_brand_presence`), with SQLAlchemy 2 models for all tables. See
[database migrations](database-migrations.md) for the complete revision map,
compatibility decisions and validation commands.

Services and APIs exist for auth, creator setup, brand setup, campaigns (describe →
confirm → publish) and social connections ([API](../api/README.md)). Matching,
proposals, collaborations, RAG and the Wall are future work.

The five original models are retained and extended:

- `User`
- `CreatorProfile`
- `BrandProfile`
- `Campaign`
- `Proposal`

User roles:

- `CREATOR`
- `BRAND`
- `ADMIN`

Additional implemented entity groups:

- Dual-role membership (`UserRoleRow`)
- Creator preferences, rate-card history and availability
- Social accounts (creator **or** brand: `profile_id` + `profile_kind`), metric
  snapshots, content and sync logs; social connections in progress
- Brand setup (company, contact and billing, completeness, publishing), brand products
  with price and status
- Campaign requirements (confirmed by a person), discovery/competitor policies
- Creator representations and content clusters
- Match scores/evidence, exclusions, model versions, pair labels and experiment runs
- Proposal versions, collaborations, agreements, messages and outcomes
- Documents, document chunks and AI execution logs
- Wall posts, comments, reactions and follows

PostgreSQL remains the source of truth for structured marketplace data. pgvector
columns and HNSW indexes are present for creator representations, content clusters
and document chunks; embedding generation and retrieval services are not yet implemented.
