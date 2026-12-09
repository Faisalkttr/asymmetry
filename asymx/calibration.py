def brier(preds, outcomes):
    assert len(preds) == len(outcomes) and len(preds) > 0
    return sum((p - o) ** 2 for p, o in zip(preds, outcomes)) / len(preds)