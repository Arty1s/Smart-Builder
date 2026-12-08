import pytest


def _has_cycle(edges):
    # edges: list of (task, dep)
    from collections import defaultdict, deque

    graph = defaultdict(list)
    indeg = defaultdict(int)
    nodes = set()
    for a, b in edges:
        graph[b].append(a)  # b -> a
        indeg[a] += 1
        nodes.add(a)
        nodes.add(b)
    for n in nodes:
        indeg.setdefault(n, 0)
    q = deque([n for n in nodes if indeg[n] == 0])
    cnt = 0
    while q:
        u = q.popleft()
        cnt += 1
        for v in graph[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    return cnt != len(nodes)


@pytest.mark.mock
def test_dag_cycle_detection():
    acyclic = [(2, 1), (3, 1), (4, 2), (4, 3)]
    assert _has_cycle(acyclic) is False

    cyclic = [(2, 1), (3, 2), (1, 3)]
    assert _has_cycle(cyclic) is True
