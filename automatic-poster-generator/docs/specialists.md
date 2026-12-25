# Specialist usage policy

Accepted by the owner on 24 Dec 2026. The six definitions are in [../.claude/agents/](../.claude/agents/). They have no tools, see only what
they are sent, and advise only. The coordinator (the main Claude session) decides when a review is worthwhile.

**One specialist per question;** two only when the questions differ. Never the same assignment twice.

| Specialist | Use for | Not for |
|---|---|---|
| `gep-correctness` | Approval, release, retry and recovery sequences | Money or public-claim policy |
| `gep-safety` | Spending, privacy, permissions, permits, public claims | Repeating a correctness review |
| `gep-testing` | High-risk or unclear test selection, weakened tests, unstable failures | Routine targeted runs |
| `gep-architecture` | Significant changes to shared data, storage, sync, interfaces or test infrastructure | Isolated fixes |
| `gep-product` | Meaningful changes to a family workflow | Small wording or style edits |
| `gep-research` | Conflicting documents or references | Simple lookups |

**Every request includes** a cleaned excerpt, one clear question, the settled rules that apply and what is already known. No private
information, real client data, credentials, ledger contents or B2 material.

**Reports** are about 350 words and five substantive findings, most serious first. Say so in the request, because the definitions name a shorter
default. A significant risk may exceed this and is never left out for length.

**Afterwards** the coordinator checks each finding against the code and records it as confirmed, rejected or unproven. Specialists never
approve spending, release or skipped protected tests.

## Family rules to paste into every `gep-product` request

- Granddad, Uncle or the owner can each check and approve alone. A second person is never compulsory.
- There are exactly three main tabs: Today, Developer deals and Saved posts.
- Buttons are large and clear. Phone layouts and enlarged text must work.
- No compulsory editor or provider choice.
- Unfinished work is kept, and the screen says where to find it.
- Every refusal says in plain words what is missing and what to do next.
- Downloading, copying or opening Meta never marks a post as Posted.
- Simplify effort, never a required check.

## Versions and restoring

- The six files are kept in Git exactly as they are used. `.claude/launch.json` and `settings.local.json` stay ignored.
- **The repository is public.** Before any change is pushed, read the file for names, contacts, paths, keys and customer data.
- Each change needs the owner's approval, its own pull request, and one small made-up example tried before and after.
- To restore one, take that named file from Git and compare its SHA-256. A branch from before they were added does not contain them, so
  switching to it removes them from the folder until you switch back.

SHA-256 of the versions first added (25 Dec 2026):

| File | SHA-256 |
|---|---|
| `gep-architecture.md` | `5fa265a483cfc4765d4405745c31e336e07ec1a18a117524b37d0d0c4e0a4f70` |
| `gep-correctness.md` | `40df4d4e0a9ba89e2388de0c1d0181e1d75448e85f7bdba5d93b20fe327bcfd0` |
| `gep-product.md` | `5f1c50102459c0c1f6bae4368f5c4522580bc26d36b3d5373688b4547398a7f0` |
| `gep-research.md` | `3ff584579d43d92c6f59624366b3580f8b6c5d7bb920cb5eefcad57c2a1e8108` |
| `gep-safety.md` | `6e9ff0ecb8a651859a8f0ec281e9cc631e5e1c90791bc4653222b7262207eaa5` |
| `gep-testing.md` | `f1e007bdef1473bf4765ef8de7ac1617e33e831a4d414f0488b255234b0334c2` |
