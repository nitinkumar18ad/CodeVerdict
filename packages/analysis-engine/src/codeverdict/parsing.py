"""Extract declarations and import references without loading repository code."""

from pathlib import PurePosixPath

import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Parser

from codeverdict import source_language
from codeverdict.logic import missing_data

GRAMMARS = {
    "python": Language(tree_sitter_python.language()),
    "javascript": Language(tree_sitter_javascript.language()),
    "typescript": Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
}
KINDS = {
    "function_definition": "function", "function_declaration": "function",
    "generator_function_declaration": "function", "method_definition": "method",
    "class_definition": "class", "class_declaration": "class",
    "interface_declaration": "interface", "type_alias_declaration": "type",
}


def syntax_tree(path: str, data: bytes):
    grammar = "tsx" if path.lower().endswith(".tsx") else source_language(path)
    parser = Parser(GRAMMARS[grammar])
    root = parser.parse(data).root_node
    if not root.has_error or grammar not in {"tsx", "javascript"}:
        return root

    # Tree-sitter can interpret a literal ampersand as an incomplete HTML
    # entity. Retry only JSX text and quoted JSX attributes. Never rewrite
    # expressions, original source, line breaks, or byte offsets.
    adjusted = None
    stack = [root]
    while stack:
        node = stack.pop()
        parent = node.parent
        if node.is_error and parent is not None and data[node.start_byte:node.start_byte + 1] == b"&":
            text = parent.type == "jsx_element"
            attribute = (parent.type == "string" and parent.parent is not None
                         and parent.parent.type == "jsx_attribute")
            if text or attribute:
                fragment = data[node.start_byte:node.end_byte]
                if not any(mark in fragment for mark in (b"{", b"}", b"<", b">")):
                    if adjusted is None:
                        adjusted = bytearray(data)
                    adjusted[node.start_byte:node.end_byte] = fragment.replace(b"&", b" ")
                    continue
        stack.extend(child for child in node.named_children if child.has_error)
    if adjusted is not None:
        retry = parser.parse(bytes(adjusted)).root_node
        if not retry.has_error:
            return retry
    return root


def parse(path: str, data: bytes) -> dict:
    language = source_language(path)
    root = syntax_tree(path, data)
    symbols, imports, hints = [], [], []
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.named_children))
        if (language != "python" and not root.has_error
                and node.type in {"statement_block", "program"}):
            hints.extend(missing_data(node))
        start = node.start_point.row + 1
        end = max(start, node.end_point.row + int(node.end_point.column > 0))
        span = {"start_line": start, "end_line": end}
        name = node.child_by_field_name("name")
        kind = KINDS.get(node.type)
        if node.type == "variable_declarator":
            value = node.child_by_field_name("value")
            if value and value.type in {"arrow_function", "function_expression"}:
                kind = "function"
        if kind and name and name.type in {"identifier", "property_identifier", "type_identifier"}:
            symbols.append(dict(span, kind=kind, name=name.text.decode()))
        sources = []
        if node.type == "import_from_statement":
            sources = [node.child_by_field_name("module_name")]
        elif node.type == "import_statement" and language == "python":
            sources = [child.child_by_field_name("name") or child
                       for child in node.children_by_field_name("name")]
        elif node.type in {"import_statement", "export_statement"}:
            sources = [node.child_by_field_name("source")]
        elif node.type == "call_expression":
            fn = node.child_by_field_name("function")
            args = node.child_by_field_name("arguments")
            if fn and fn.text in {b"require", b"import"} and args and args.named_child_count:
                arg = args.named_child(0)
                if arg.type == "string":
                    sources = [arg]
        for source in sources:
            if source and source.end_byte - source.start_byte <= 512:
                imports.append(dict(span, module=source.text.decode().strip("\"'")))
    return {"missing_data": hints, "language": language, "module": PurePosixPath(path).stem,
            "syntax_errors": root.has_error, "symbols": symbols, "imports": imports}
