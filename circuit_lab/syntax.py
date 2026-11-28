import io
import keyword
import tokenize


HIGHLIGHT_COLORS = {
    "keyword": "#7c3aed",
    "string": "#15803d",
    "comment": "#6b7280",
}


def python_spans(source):
    """Return (tag, start, end) positions suitable for Tk Text tags."""
    spans = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            if token.type == tokenize.NAME and keyword.iskeyword(token.string):
                tag = "keyword"
            elif token.type == tokenize.STRING:
                tag = "string"
            elif token.type == tokenize.COMMENT:
                tag = "comment"
            else:
                continue
            spans.append((tag, token.start, token.end))
    except (tokenize.TokenError, IndentationError):
        pass
    return spans


def highlight_text(widget, colors=None):
    colors = HIGHLIGHT_COLORS if colors is None else colors
    for tag in HIGHLIGHT_COLORS:
        widget.tag_configure(tag, foreground=colors[tag])
        widget.tag_remove(tag, "1.0", "end")
    source = widget.get("1.0", "end-1c")
    for tag, start, end in python_spans(source):
        widget.tag_add(tag, f"{start[0]}.{start[1]}", f"{end[0]}.{end[1]}")
