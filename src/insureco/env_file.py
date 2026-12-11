"""Setting and removing settings in a `.env` file, keeping every other line."""

from collections.abc import Iterable, Mapping


def key_of(line: str) -> str:
    """The key a line sets, or "" for a comment or a blank line."""
    if line.lstrip().startswith("#") or "=" not in line:
        return ""
    return line.split("=", 1)[0].removeprefix("export ").strip()


def value_of(text: str, key: str) -> str | None:
    """The value a key is set to, without its quotes, or None when it isn't set."""
    for line in text.splitlines():
        if key_of(line) == key:
            value = line.split("=", 1)[1].strip()
            quoted = len(value) > 1 and value[0] == value[-1] and value[0] in "'\""
            return value[1:-1] if quoted else value
    return None


def set_values(text: str, values: Mapping[str, str]) -> str:
    """Set each key, in place when the file has it, at the end when it doesn't.
    Values are single-quoted, so spaces and `&` in them stay literal; none may
    hold a `'`, which the keys and percent-encoded URLs written here never do."""

    def setting(key: str) -> str:
        return f"{key}='{values[key]}'"

    lines, done = [], set()
    for line in text.splitlines():
        key = key_of(line)
        if key in values:
            if key not in done:
                lines.append(setting(key))
                done.add(key)
        else:
            lines.append(line)
    lines += [setting(key) for key in values if key not in done]
    return "\n".join(lines) + "\n"


def remove_keys(text: str, keys: Iterable[str]) -> str:
    """Remove every line setting one of `keys`."""
    gone = set(keys)
    kept = [line for line in text.splitlines() if key_of(line) not in gone]
    return "\n".join(kept) + "\n" if kept else ""
