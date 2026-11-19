# Guide addendum 03 (consistency rules from the first annotator reports)

Clarifications only; no labels or definitions change. Reviewers apply these to every batch so
earlier drafts and later drafts end up consistent.

1. **Mixed-language lines in English captions.** A full, meaningful line or sentence (including a
   call to action such as "पूरा वीडियो ज़रूर देखें!") counts as mixing:
   - Hindi in any script → `hinglish`, `lang_detail` "Hindi-English code-mix" (add
     "(Devanagari line)" when the Hindi is in Devanagari). This follows the approved
     "Hindi-English code-mixed" definition.
   - Another Indian language → `other_indian_languages_and_dialects`, `lang_detail`
     "<Language>-English code-mix", `conf` at most medium, flag `ambiguous_language`.
   - A non-Indian foreign language → `english`, flag `ambiguous_language`.
   Single words or exclamations stay `english` (addendum 01).
2. **Sponsored posts that also judge a product.** If the caption mainly evaluates
   (pros/cons, verdict, rating) → `purpose = review` with the `review` format. If it mainly pitches
   → `purpose = promote`. Commercial intent is judged separately.
3. **Unnamed recommendations** ("Comment 'APP' and I'll share the name") with no brand named and
   no disclosure → `organic`, `conf` medium.
4. **Topic-free trend captions** ("Recreated this trend with my own twist… Rate it out of 10!")
   → `cat_check = insufficient_text`, `cap_cat = unclear`, `sub` null.
5. **Relatable-meme captions under a Comedy reference** ("Rate this on the relatable scale") →
   `consistent`, `sub = comedy__comedy_other`, tag `relatable_comedy` where supported, `conf`
   medium. The same meme under a non-comedy reference is a `conflict` with `cap_cat = comedy`.
6. **Musical instrument practice/lessons** → `music_and_dance__songs_and_music_general`.
7. **Own release or product with "#ad"** → `self_promotion` when the caption says it is the
   creator's own ("our new …", "my course"), even with "#ad"; flag `disclosure_present`.
