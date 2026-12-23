# Agents_365 Studio: local operator pilot

This is a fictional-data pilot, not production or an approval to publish. The
ZIP from the scripted rehearsal includes a scoped agent, the CSV input, the
cited draft, a portable review, its separately retainable SHA-256, an unsigned
feedback receipt, and measured acceptance evidence.

## Try the workflow

1. From the matching Agents_365 checkout with its existing dependencies
   installed, start `streamlit run studio_app.py --server.address 127.0.0.1`.
   Do not use real customer data or connect a live service.
2. Select **Build an agent → Campaign Brief Team**. Enter agent name
   **Fictional community event brief**, audience **Local pilot reviewer**,
   repository **example/campaign-team**, tenant **fictional-pilot**, campaign
   **community-event**, and sections **audience, objective, offer, measure**.
   Select **Build runnable agent**.
3. Under **Review campaign brief**, select **Upload a file** and CSV, choose
   `campaign-source.csv`, then select **Prepare campaign brief**. Check all four
   citations. Save the review file and keep its displayed SHA-256 separately.
4. Open a fresh local Studio session. Select **Reopen Campaign Review**, choose
   the saved file, paste its retained SHA-256, then select **Verify and reopen
   review**. You can also use the ZIP's sample review and `review-sha256.txt`.
   Confirm the same cited draft appears without rebuilding and no prior
   feedback or approval is loaded.
5. Record an acknowledgment or request for changes, with a name and reason.
   Download the receipt. It is unsigned, the identity is self-declared, and
   nothing is sent, deployed, or published.
6. Change a character in the retained digest and try reopening. Confirm the old
   draft and receipt are no longer shown and the review is refused.

## Record what you observed

After the manual run, choose **Record Pilot Observations** in localhost Studio.
Upload the original pilot ZIP and supply its separately retained SHA-256 (the
script's proof prints this as `bundle_sha256`). Select what you personally
observed, enter elapsed seconds and manual file edits, add a note for any
failure or edit, then attest and download the unsigned record. Leave unobserved
checks as **Not observed**. The resulting record binds these observations to
the exact pilot artifacts; it does not verify identity, replace automated
evidence, or authorize a release.

## Acceptance and measurement

A local operator should record elapsed time, successful checkpoints, wrong-input
rejections, and any manual file edits or blockers. Pass requires all four cited
sections, an exact second-session restore, feedback bound to the original draft,
and no release authority. In the scripted run, all 15 Studio planning roles are
checked, the three-agent workflow performs one repair, and wrong digest, rehashed
source mutation, and cross-tenant input must all be refused.

`acceptance.json` identifies the exact commit that ran, input/output digests,
checkpoint durations, and blocked cases. Its timings are from automated
Streamlit AppTest with simulated file uploads, not a manual human usability
trial or a browser, security, or production certification.

Run the same scripted pilot from a clean checkout. Use new paths outside the checkout:

```sh
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false python scripts/studio_operator_pilot.py \
  --output /tmp/studio-operator-pilot.json --bundle /tmp/studio-operator-pilot.zip
```
