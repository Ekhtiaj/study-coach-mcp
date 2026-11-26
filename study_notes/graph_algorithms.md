# Graph Algorithms — Lecture Notes

## Representations
- **Adjacency List**: space O(V+E), best for sparse graphs
- **Adjacency Matrix**: space O(V²), O(1) edge query, dense graphs

## BFS & DFS
- **BFS**: shortest path in unweighted graphs; queue; O(V+E)
- **DFS**: connectivity, cycle detection, topological order; stack/recursion; O(V+E)

## Shortest Paths
| Algorithm | Use when | Complexity |
|-----------|----------|------------|
| Dijkstra | non-negative weights | O((V+E) log V) with heap |
| Bellman-Ford | negative edges, detect neg cycles | O(VE) |
| Floyd-Warshall | all-pairs | O(V³) |

## MST
- Kruskal: sort edges + Union-Find
- Prim: grow tree from a vertex with priority queue

## Topological Sort
Only on DAGs. Kahn's algorithm (indegrees) or DFS finishing times.

## Exam Pitfalls
- Using Dijkstra with negative weights
- Forgetting visited set → infinite loops
- Confusing BFS distance with weighted shortest path
