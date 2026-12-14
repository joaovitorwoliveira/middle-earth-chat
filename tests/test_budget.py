import concurrent.futures

from guide.budget import Budget


def test_budget_is_persistent_and_concurrent_requests_cannot_exceed_limit(tmp_path):
    budget = Budget(tmp_path / 'budget.db', 4)
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: budget.reserve(), range(12)))
    assert sum(results) == 4
    assert not Budget(tmp_path / 'budget.db', 4).reserve()
