# Optional model fingerprinting

Use fingerprinting to compare response distributions with known references.
Use Experiment A's closed-book rubric to measure performance. A fingerprint
supports statistical resemblance, even when the closest label is an older GPT.

1. Select an established public probe and reference library before sampling.
   Record the probe and scorer versions, reference snapshot, test conditions
   and library gaps, including absent models or unmatched collection settings.
2. Run each published prompt verbatim in its own verified isolated session per arm.
   Match the account, client/version, reasoning effort and tier. Disable tools
   and web access. Inspect original responses and exposed tool events. For
   numeric probes, use the method's own parser and validity criteria. Record the
   usable number count and completion state for each reply. Exclude tool-generated
   values and retain failed attempts with reasons.
3. Use the statistical ranking and sample requirements from the chosen method.
   Report request labels, attempted and valid sample counts, observed ranks or
   scores and available uncertainty. Label partial rankings. Interpret results
   within the reference library and calibration and state the effect of important
   missing candidates or settings. Apply thresholds only in the method and
   calibration where they are justified.
4. Trace the probe, reference library and scorer before counting corroboration.
   Dubias and a frontend using the same evidence count as one source.

Read [Dubias's ranking method](https://lm.ikale.io/docs/en/principles/ranking/)
and [manual chat procedure](https://lm.ikale.io/docs/en/web/) for the current
format and sample requirements. Use an existing authorized local scoring route
if available. Use a web scorer only with authorized, shareable output from its
public probes. Keep credentials, private prompts, session records and account
details local. Skip fingerprinting when no authorized scoring route is available.
