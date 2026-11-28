# Intellectual property and open-source governance

Decision record — 2026-11-29

The project owner's instruction is to protect original work while retaining an open-source project, with Prasyn Technologies as the intended rights holder and project steward. This document records that instruction and the proposed release controls; it is not an executed assignment, registration, or legal determination of title.

## Existing releases
The repository currently includes CC0 1.0 Universal. The existing dedication and any fallback license apply according to their terms. A new notice, changed repository license, deletion, or change in repository visibility cannot retrospectively extinguish valid rights already granted. Original authorship and copyright ownership are different questions. Do not claim exclusivity over material already dedicated to the public domain.

## Prospective licensing decision
Before publishing additional protectable original code, the owner must explicitly select a prospective license and approve an inventory of rights and affected components. Recommended candidate: AGPL-3.0-only for eligible new software, because its network-use provision requires corresponding source availability for covered modified software used over a network. Commercial use remains permitted. Apache-2.0 is the permissive alternative; it permits closed-source downstream derivatives subject to its distribution conditions. A dual commercial license is possible only for material for which Prasyn holds sufficient rights and after legal compatibility review. No new license is applied by this document.

Official references:
- CC0 legal code: https://creativecommons.org/publicdomain/zero/1.0/legalcode
- GNU AGPL v3: https://www.gnu.org/licenses/agpl-3.0.html
- Apache License 2.0: https://www.apache.org/licenses/LICENSE-2.0

## Provenance and ownership gates
- Preserve repository history, commit authorship, release hashes, third-party notices and existing license texts.
- Maintain a private, dated inventory of original work, contributor assignments or applicable agreements, and third-party dependencies/license obligations. Verify the exact legal name of the entity and its authority to license the work. GitHub commit authorship does not prove legal ownership.
- Record whether a contribution was human-authored, AI-assisted, externally contributed, or derived from third-party material; retain appropriate evidence and do not assume every generated output is protectable.
- Establish a reviewed contributor policy and, where needed for dual licensing, a signed contributor agreement or assignment. A DCO alone is not a copyright assignment.
- Keep customer data, credentials, internal operational configuration, nonpublic product work and trade secrets outside public repositories. Do not use this public repository for undisclosed proprietary material.
- Review trademark availability and registration separately. Do not claim registration absent evidence.
- Obtain qualified legal advice on title, applicable jurisdiction, contributor rights, patent implications and license compatibility before a prospective license change.

## Release hold
Do not publish new protectable implementation under the current CC0 default while a different prospective license is under consideration. Existing public branches retain their existing terms; review and documentation can continue. No license rewriting, retroactive restrictions, history rewriting, or merge to main solely on this notice. Owner selects license; independent review checks exact scope, license texts, provenance and dependency compatibility before release.
