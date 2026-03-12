# Spec: [Feature Name]

> **Status**: `draft` | `review` | `approved` | `in-progress` | `done` | `evolving`
> **Area**: `frontend` | `backend` | `ml` | `full-stack`
> **Last updated**: YYYY-MM-DD

---

## 1. Problem / motivation

*One paragraph: what gap or pain point does this feature address?
Be specific about what currently happens vs. what should happen.*

---

## 2. Requirements

### Must-have
- [ ] Requirement 1
- [ ] Requirement 2

### Nice-to-have
- [ ] Requirement 3

### Out of scope
- Item that might seem related but is explicitly not included

---

## 3. Architectural considerations

*Where does this change live in the stack? What are the key design decisions?*

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Example | ... | ... | A | ... |

*List any constraints, performance implications, or security considerations.*

---

## 4. Implementation plan

Break the work into small, independently testable phases. Each phase should be shippable on its own.

### Phase 1 — [Short name]

**Goal**: One sentence on what this phase delivers.

**Changes**:
- `backend/api/X.py` — add endpoint `GET /api/...`
- `backend/schemas.py` — add `XRead` schema
- `frontend/lib/api.ts` — export `getX()`
- `frontend/app/X/page.tsx` — render the data

**Test plan**:
- Unit: ...
- Integration: ...
- E2E (if applicable): ...

### Phase 2 — [Short name]

*(repeat pattern)*

---

## 5. Open questions

- [ ] Question that needs an answer before or during implementation
- [ ] Another open question

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| YYYY-MM-DD | Initial draft | ... |
