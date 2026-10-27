# Integrations

This folder explains external integrations.

For Instagram social-page and saved-JSON database imports, see
[Instagram Adapter Import](instagram-adapter-import.md).

For the YouTube social-page database import, see
[YouTube Adapter Import](youtube-adapter-import.md) and the
[column mapping audit](youtube-adapter-mapping-audit.md).

For the Bluesky social-page and saved-JSON database imports, see
[Bluesky Adapter Import](bluesky-adapter-import.md).

Brand accounts (brand setup D01) are saved by the same three adapters, profile and
numbers only: see the "Brand accounts" section of each adapter doc above, and
[brand-setup/BACKEND_IMPLEMENTATION.md](../brand-setup/BACKEND_IMPLEMENTATION.md) §7.

Current status:

- YouTube integration folder exists as a placeholder.
- Instagram integration folder exists as a placeholder.
- MCP is not implemented yet.
- Helix is not implemented yet.

Important rule: external integrations must not be mandatory for the base application to start.

If an external API is down or credentials are missing, BrandBridge AI should still support core local development.
