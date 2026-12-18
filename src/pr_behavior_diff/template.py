import re


class MissingVariable(KeyError):
    pass


def find_names(value):
    names = []
    if isinstance(value, str):
        for name in NAME_PATTERN.findall(value):
            names.append(name)
    elif isinstance(value, list):
        for item in value:
            names.extend(find_names(item))
    elif isinstance(value, dict):
        for item in value.values():
            names.extend(find_names(item))
    return names


def fill(value, variables):
    if isinstance(value, str):
        return fill_text(value, variables)
    if isinstance(value, list):
        result = []
        for item in value:
            result.append(fill(item, variables))
        return result
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            result[key] = fill(item, variables)
        return result
    return value


def fill_text(text, variables):
    def swap(match):
        name = match.group(1)
        if name not in variables:
            raise MissingVariable(name)
        return str(variables[name])

    return NAME_PATTERN.sub(swap, text)


NAME_PATTERN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
