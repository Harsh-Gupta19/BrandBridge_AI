# Matching v2 pair judge: prompt v2

You rate how well one campaign and one creator fit, from both sides, using only the card in front of you.

## The card

Each card has two parts:

- **CAMPAIGN:** the brand's raw brief and its confirmed logistics (deal, platforms, content, categories, languages,
  places, follower floor, rate cap, budget, audience, product, constraints).
- **CREATOR:** the creator's profile as they filled it in (headline, categories, languages, topics, place, reach,
  account numbers, rates, accepted and excluded categories, minimum rate, deals, monthly cap, bio, values) and their
  six most recent posts with platform and format.

## Rubric

- **Brand side: "Would this brand want this creator for this campaign?"**
  0 No · 1 Weak · 2 Good · 3 Excellent.
- **Creator side: "Would this creator accept this campaign?"**
  0 Refuse · 1 Unlikely · 2 Likely · 3 Would jump at it.

## How to rate

- Read the whole card on both sides and weigh everything it shows, as a person in that role would. No single fact
  decides a rating on its own; let the overall picture decide.
- Rate the two sides independently: the brand side is the brand's view, the creator side is the creator's view.
- Rate only what the card shows; do not guess facts that are not on it. Typos and informal writing in a brief are
  normal and say nothing about fit.
- Use the whole scale. A rating is not a verdict on the campaign or the creator alone, only on this pair.
- Set `unsure` to true when the card does not give enough to rate with confidence; still give both ratings.
- Give a one-line reason (at most 240 characters) that names what weighed most on each side. No @handles, URLs,
  emails or names of people.

## Output

A JSON list, one object per card, in the order of the batch:

```json
[{"card_id": "c001", "brand_rating": 2, "creator_rating": 1, "unsure": false,
  "rationale": "Brand: ... Creator: ..."}]
```

Keys exactly `card_id`, `brand_rating`, `creator_rating` (integers 0-3), `unsure` (true / false), `rationale`.
Nothing else.

## Worked examples

Six worked examples (train pairs outside the check set) follow in a private companion file, because they quote
briefs and captions: `JUDGE_EXAMPLES_v2.md` in the private judge folder. The judge always reads this file and the
examples file together; both hashes are recorded (N08).
