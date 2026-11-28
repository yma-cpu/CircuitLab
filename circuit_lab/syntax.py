import io
import keyword
import re
import tokenize


HIGHLIGHT_COLORS = {
    "keyword": "#7c3aed",
    "string": "#15803d",
    "comment": "#6b7280",
    "preprocessor": "#7c3aed",
}

CPP_KEYWORDS = frozenset({
    "auto", "bool", "break", "case", "char", "class", "const", "continue",
    "default", "do", "double", "else", "enum", "false", "float", "for",
    "if", "int", "long", "namespace", "new", "nullptr", "private",
    "protected", "public", "return", "short", "signed", "sizeof", "static",
    "struct", "switch", "template", "this", "true", "typedef", "unsigned",
    "using", "virtual", "void", "volatile", "while", "HIGH", "LOW",
    "INPUT", "OUTPUT", "INPUT_PULLUP",
})
CPP_TOKEN = re.compile(r'//.*|/\*|"(?:\\.|[^"\\])*"?|\'(?:\\.|[^\'\\])*\'?|[A-Za-z_]\w*')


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


def cpp_spans(source):
    """Return lightweight C++/Arduino highlighting spans."""
    spans = []
    in_comment = False
    for line_number, line in enumerate(source.splitlines(), 1):
        position = 0
        if not in_comment and line.lstrip().startswith("#"):
            spans.append(("preprocessor", (line_number, 0), (line_number, len(line))))
            continue
        while position < len(line):
            if in_comment:
                end = line.find("*/", position)
                stop = len(line) if end < 0 else end + 2
                spans.append(("comment", (line_number, position), (line_number, stop)))
                position = stop
                in_comment = end < 0
                continue
            match = CPP_TOKEN.search(line, position)
            if match is None:
                break
            token = match.group()
            if token == "/*":
                in_comment = True
                position = match.start()
                continue
            if token.startswith("//"):
                tag = "comment"
            elif token.startswith(('"', "'")):
                tag = "string"
            elif token in CPP_KEYWORDS:
                tag = "keyword"
            else:
                position = match.end()
                continue
            spans.append((tag, (line_number, match.start()), (line_number, match.end())))
            position = match.end()
    return spans


def highlight_text(widget, colors=None, language="python"):
    colors = HIGHLIGHT_COLORS if colors is None else colors
    for tag in HIGHLIGHT_COLORS:
        widget.tag_configure(tag, foreground=colors[tag])
        widget.tag_remove(tag, "1.0", "end")
    source = widget.get("1.0", "end-1c")
    spans = cpp_spans(source) if language == "arduino" else python_spans(source)
    for tag, start, end in spans:
        widget.tag_add(tag, f"{start[0]}.{start[1]}", f"{end[0]}.{end[1]}")
