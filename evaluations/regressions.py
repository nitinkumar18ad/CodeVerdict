"""Small trusted regression examples for specific suggestions, never executing input files."""


def assessment(case, finding):
    if finding["rule"] != "model-interpretation":
        return None
    advice = finding["suggested_fix"]
    if case == "zero" and advice == "Handle empty inputs first.":

        def mean(items):
            return sum(items) / len(items) if items else 0

        return mean([]) == 0 and mean([2, 4]) == 3
    if case == "upsert-old" and advice == "Compare only the path portion.":

        def verb(action):
            return "PUT" if action.partition("?")[0] == "" else "POST"

        return [verb(s) for s in ("", "?wait=true", "/query", "/delete?wait=true")] == [
            "PUT",
            "PUT",
            "POST",
            "POST",
        ]
    if case == "slow" and advice == "Build a set before repeated lookups.":
        # Contract is integer IDs. Left order and duplicates must survive.
        def shared(left, right):
            lookup = set(right)
            return [x for x in left if x in lookup]

        return shared([3, 5, 3, 1], [1, 3]) == [3, 3, 1] and not shared([1], [])
    return None
