# Compare assistants on the same brief

Use this procedure to separate technical completion from aesthetic preference. The included fox example is an edited teaching artifact. Replaying it measures packaging and browser behavior only.

## A reproducible small trial

Use examples/fox/commission.json and the three included photographs unchanged. Save the revision, assistant and host, model settings, input mode, attempt limit, available tools and actual costs. Give every assistant the same interview answers and access to the same images or descriptions. Never change the prompt for a single participant mid-comparison.

For a file-based host follow the [skill](../skills/creative-engine/SKILL.md) from an empty directory. Supply the commission, withhold the finished example and give the assistant a maximum of three checked versions per direction. Archive the first version even when later versions pass. For the optional paid runner, choose one authorized provider per run. Use the same cap and the same input mode. Never run a paid comparison in CI.

For two or more web-auto runs use

```sh
python tools/compare.py work/blind runs/first runs/second
```

The script verifies the commission fingerprint, input mode and accepted page digests. Only accepted pages go into the randomized review folder. The key records all runs, including failures. Share only the review folder with authorized evaluators. The script hides model labels in filenames. Source comments or page content can still reveal identity. If fewer than two samples pass, report completion counts and withhold a preference result.

## Review before looking at the key

- At 1440 × 900 and 390 × 844, record what the first frame asks you to look at. Identify the reading order without scrolling.
- Scroll forward, stop midway, reverse and try reduced motion. Describe what changed and whether the motion helped you understand an action.
- Inspect phone crops, legibility, navigation, focus and the ending. Ask an independent reader what they would do after encountering the animal.
- Choose a page or a tie and cite a specific moment. Reveal identities only after recording the choice. Report accepted runs over all attempts, first-pass failures, time and cost separately from votes.

A single brief cannot establish parity between models. For wider evaluation preregister several unlike briefs, repeated independent runs, balanced ordering and independent readers. Report coverage, missing comparisons and ties. Keep hand-edited variants in a separate group.
