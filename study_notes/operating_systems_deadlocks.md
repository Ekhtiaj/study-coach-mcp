# Operating Systems — Deadlocks

## Four Necessary Conditions (Coffman)
1. **Mutual Exclusion** — resource not shareable
2. **Hold and Wait** — holds resource while waiting for another
3. **No Preemption** — resources released voluntarily
4. **Circular Wait** — circular chain of waiting processes

Breaking ANY one condition prevents deadlock.

## Detection
- Wait-for graph: cycle ⇒ deadlock (single instance resources)
- Banker's-style resource-allocation matrix for multiple instances

## Prevention vs Avoidance
| Strategy | Idea |
|----------|------|
| Prevention | Negate a Coffman condition (e.g., request all at once) |
| Avoidance | Banker's Algorithm — only grant safe-state requests |
| Detection + Recovery | Allow deadlock, then kill/rollback processes |

## Banker's Algorithm (intuition)
Keep the system in a **safe state**: there exists an order to satisfy all max claims without deadlock.

## Exam Keywords
safe state, unsafe state, claim matrix, allocation, need = max − allocation

## Common Mistakes
- Confusing deadlock with starvation
- Thinking unsafe ⇒ already deadlocked (unsafe only means deadlock *possible*)
