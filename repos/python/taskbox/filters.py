"""Pure filters over task lists."""

FILTERS = {
    "all": lambda t: True,
    "active": lambda t: not t["done"],
    "done": lambda t: t["done"],
}


def apply_filter(tasks, name):
    return [t for t in tasks if FILTERS.get(name, FILTERS["all"])(t)]


def count_remaining(tasks):
    return sum(1 for t in tasks if not t["done"])
