"""Conservative JS/TS hints. Only report a linked fallback and classification in one block."""

import re


def _empty_default(expr):
    if expr.type == "arrow_function":
        expr = expr.child_by_field_name("body")
    if not expr or expr.type != "ternary_expression":
        return False
    condition = expr.child_by_field_name("condition")
    fallback = expr.child_by_field_name("alternative")
    if not condition or not fallback or fallback.type != "number":
        return False
    if not re.fullmatch(rb"[\w$]+\s*\.\s*length\s*>\s*0", condition.text):
        return False
    return bool(re.fullmatch(rb"0(?:\.\d+)?", fallback.text))


def _reads(expr, origins):
    pending = [expr]
    while pending:
        token = pending.pop()
        if token.type == "identifier" and token.text in origins:
            yield origins[token.text]
        elif token.type not in {"arrow_function", "function_expression", "class"}:
            pending.extend(token.named_children)


def missing_data(block):
    """Track local declarations, including calls to an averaging helper, in source order."""
    origins = {}
    for stmt in block.named_children:
        if stmt.type != "lexical_declaration":
            continue
        for decl in stmt.named_children:
            name, expr = decl.child_by_field_name("name"), decl.child_by_field_name("value")
            if (
                not name
                or name.type != "identifier"
                or not expr
                or expr.end_byte - expr.start_byte > 4096
            ):
                continue
            if _empty_default(expr):
                origins[name.text] = expr.start_point.row + 1
                continue
            if not origins:
                continue
            if expr.type == "ternary_expression":
                condition = expr.child_by_field_name("condition")
                label = expr.child_by_field_name("consequence")
                if (
                    condition
                    and label
                    and label.type == "string"
                    and label.text[1:-1].lower() == b"low"
                ):
                    match = re.fullmatch(rb"([\w$]+)\s*<=?\s*(\d+(?:\.\d+)?)", condition.text)
                    if match and match[1] in origins and float(match[2]) > 0:
                        yield origins[match[1]], expr.end_point.row + 1
                continue
            if expr.type in {"call_expression", "binary_expression", "identifier"}:
                source = next(_reads(expr, origins), None)
                if source:
                    origins[name.text] = source
