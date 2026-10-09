BrandBridge AI — v6 screens importer (Figma desktop)
====================================================

What it does
  Rebuilds the page "Screens · by flow (v6)" in the open Figma file:
  10 flow sections (in the order people walk them), 50 editable screens
  (real vectors and text, not images), a numbered label above each screen
  and a notes card beside it (user goal, where it sits, what it is for,
  actions, states, developer notes).

How to run it (Figma desktop app, about 2 minutes)
  1. Unzip this folder anywhere on your computer.
  2. Open the BrandBridge AI file in the Figma desktop app.
  3. Main menu → Plugins → Development → Import plugin from manifest…
     and pick manifest.json from this folder.
  4. Main menu → Plugins → Development → "BrandBridge v6 — import screens by flow".
  5. Wait for "Done — 50 screens in 10 flow sections." in the toast at the bottom.

Notes
  - Running it again rebuilds the page from scratch, so you can re-run after updates.
  - It only touches the page "Screens · by flow (v6)" (or the old "Screens" page,
    which it renames). Cover and Components are left alone.
  - The plugin has no network access; all screens are inside code.js.
