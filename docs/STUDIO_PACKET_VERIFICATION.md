# Verify an Engineering Studio review packet

The Studio checks a completed packet before enabling download. It publishes
a **canonical packet SHA-256** next to the download. Keep that digest in a
separate trusted record before handing the packet to a reviewer.

From the checkout that implements the same Studio contract version:

```sh
python orchestrator/studio_packet_verify.py agents365-review-packet.json
python orchestrator/studio_packet_verify.py agents365-review-packet.json --expected-digest <trusted-canonical-digest>
```

- Without a trusted digest, a pass means **internal consistency**, not origin.
- With a trusted digest, a pass means the packet's semantic JSON content
  matches that digest. Whitespace and object-key ordering are not part of the
  canonical hash. Do not use a hash delivered with the untrusted file as your
  trust anchor. This is not a digital signature or a caller identity check.
- The verifier validates the intake, role sequence, deterministic role outputs,
  receipt chain, and fixture patch behavior. Exported plan and grade digests
  link to evidence in the local Studio store but do not carry the original
  records. A custom planning packet never attests that repo tests ran.
- A successful check cannot approve a patch, change access, or release
  software. Human review is still required. No external service is called.

This change was planned by the Studio using its own intake and role packets.
Implementation used a local coding worker in an isolated checkout; QA used
a second checkout to apply and test the candidate. The companion review
bundle has the frozen plan and planned-vs-actual evidence. It does not claim
that the Studio autonomously generated the implementation or that an
independent human reviewer approved it.
