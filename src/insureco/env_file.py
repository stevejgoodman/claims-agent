"""Setting and removing settings in a `.env` file, keeping every other line."""

from collections.abc import Iterable, Mapping


def key_of(line: str) -> str:
    """The key a line sets, or "" for a comment or a blank line."""
    if line.lstrip().startswith("#") or "=" not in line:
        return ""
    return line.split("=", 1)[0].removeprefix("export ").strip()


def set_values(text: str, values: Mapping[str, str]) -> str:
    """Set each key, in place when the file has it, at the end when it doesn't.
    Values are single-quoted, so spaces and `&` in them stay literal."""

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
