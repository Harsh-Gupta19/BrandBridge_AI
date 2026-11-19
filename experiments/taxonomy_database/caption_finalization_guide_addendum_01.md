# Guide addendum 01 (calibration on the 81 public captions, before any draft was frozen)

These clarify how to apply the existing definitions. They add no labels and change no definitions.

1. **Code-mixed captions.** When a Romanised Hindi phrase or sentence carries meaning in the prose
   (for example "Kaisa laga? Comment karke batao!" inside an English caption), the caption is
   Hindi-English code-mix: `lang = hinglish`, `lang_detail = "Hindi-English code-mix"`.
   Isolated Indian dish, place or festival names inside English prose stay `english`.
   Telugu, Tamil or other regional words used the same way make it
   `other_indian_languages_and_dialects` only when they carry the prose; a single exclamation
   inside English stays `english` with `ambiguous_language` flagged.
2. **Own-channel links.** "Full recipe/video on my YouTube channel, link in bio" is
   `self_promotion` only when driving people to the creator's own channel, class, product or shop
   is the main point of the caption (e.g. a dish title plus the link). When the caption has
   substantive content and the link is incidental, judge the content (usually `organic`).
3. **Own brand.** "Shop our …", "our range", "our product" means the creator's own brand:
   `self_promotion`.
4. **Hosted / gifted.** "#hosted", "Hosted by @…", "thanks to @… for sending/hosting", "#gifted"
   are gifted/PR, which the taxonomy merges into `brand_sponsored`. Flag `disclosure_present`.
5. **Recipes.** A caption that gives ingredients and/or method gets `tutorial_and_how_to`.
   A dish presented to cook without a method can still be `food_and_cooking__recipes`;
   choose `teach` only when the caption helps the viewer make it, otherwise `inform`.
6. **Hashtags as evidence.** Subject tags and topics need support in the caption prose.
   Hashtags alone are weak evidence; use them only when the caption has no other prose, and then
   lower confidence.
7. **`sha` may be omitted** in draft rows. The tool binds it from the immutable input file;
   `post_id` must always be copied exactly.
