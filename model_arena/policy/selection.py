"""Choose the first maximal legal logit, as in the frozen policies."""


def choose(logits, mask):
    return max(
        (index for index, legal in enumerate(mask) if legal), key=logits.__getitem__
    )
