import re


class PathError(ValueError):
    pass


def parse_path(path, allow_wildcard=False):
    if not isinstance(path, str) or not path.startswith("$"):
        raise PathError("path must start with $: " + str(path))
    steps = []
    rest = path[1:]
    while rest != "":
        match = KEY_STEP.match(rest)
        if match is not None:
            steps.append(match.group(1))
            rest = rest[match.end() :]
            continue
        match = INDEX_STEP.match(rest)
        if match is not None:
            steps.append(int(match.group(1)))
            rest = rest[match.end() :]
            continue
        match = WILDCARD_STEP.match(rest)
        if match is not None and allow_wildcard:
            steps.append(WILDCARD)
            rest = rest[match.end() :]
            continue
        raise PathError("bad path: " + path)
    return steps


def parse_pattern(path):
    return parse_path(path, allow_wildcard=True)


def matches(pattern, steps):
    if len(pattern) != len(steps):
        return False
    for i in range(len(pattern)):
        if pattern[i] == WILDCARD:
            if not isinstance(steps[i], int):
                return False
            continue
        if pattern[i] != steps[i]:
            return False
    return True


def extract(data, path):
    current = data
    for step in parse_path(path):
        current = take_step(current, step, path)
    return current


def take_step(current, step, path):
    if isinstance(step, int):
        if not isinstance(current, list) or step >= len(current):
            raise PathError("nothing at " + path)
        return current[step]
    if not isinstance(current, dict) or step not in current:
        raise PathError("nothing at " + path)
    return current[step]


KEY_STEP = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)")
INDEX_STEP = re.compile(r"\[(\d+)\]")
WILDCARD_STEP = re.compile(r"\[\*\]")
WILDCARD = "*"
