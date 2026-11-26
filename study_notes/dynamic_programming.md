# Dynamic Programming — Lecture Notes

## Core Idea
Dynamic Programming (DP) solves overlapping subproblems by storing intermediate
results (memoization / tabulation) instead of recomputing them.

**When to use DP**
- Optimal substructure: optimal solution contains optimal solutions of subproblems
- Overlapping subproblems: the same smaller problems appear many times

## Two Flavors
| Style | Direction | Pattern |
|-------|-----------|---------|
| Top-down (memoization) | Recursion + cache | `dp[state] = f(substates)` |
| Bottom-up (tabulation) | Iterative fill | loop over increasing sizes |

## Classic Patterns
1. **1D DP** — Fibonacci, Climbing Stairs, House Robber
2. **0/1 Knapsack** — include / exclude item decisions
3. **Unbounded Knapsack / Coin Change** — unlimited reuse
4. **LCS / Edit Distance** — 2D string DP
5. **Interval DP** — Matrix Chain Multiplication

## Climbing Stairs
```
dp[i] = dp[i-1] + dp[i-2]
dp[1] = 1, dp[2] = 2
Time O(n), Space O(n) or O(1) with rolling vars
```

## Exam Checklist
- State definition · Transition · Base cases · Complexity · Space optimization

## Pitfalls
Wrong state definition, missing base cases, off-by-one, treating independent subproblems as DP.
