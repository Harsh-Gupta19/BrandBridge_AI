# Monastery Phase B scope (user, 28 Nov)

Isolation rule D179; read-only. Real training captions allowed (D186): test never; predictions from validation;
handles and emails masked; real-caption pack local only (gitignored, dev mode only, never in a build).

1. Taxonomy view: tree + lists, definitions, cue words, counts per split, support badge, validation F1 (test F1 not computed, D185). [done]
2. Map view (home) + presentation mode; node details below the diagram in 3 tabs (How it works / Results / This caption);
   "Follow one caption" walk. [done]
3. Sample data: real validation posts (pack) or synthetic; filters by dimension, label, platform, right/wrong;
   banner "not an accuracy estimate".
4. Preprocessing walkthrough: step through one caption like the hand check (raw → removed lines with rule → typed links →
   hashtag classes → @user → Tags/Links → 256 cut → final input); stats beside it.
5. Detail views reached from map nodes, one or two cards each: Preprocessing; Calibration & abstain; Ablations & error
   analysis (+ intra-rater recheck, learning curve); Extensibility (AP vs k, balanced F1, discovery); Cost & efficiency.

Notes (user, 28 Nov): the dev-only rule for the real-caption pack applies to points 3–4. Ablations show only significant
effects; only the necessary charts. Extensibility shows both AP vs k and the balanced head-update F1 (0.13 → 0.53).
