"""Parse Markdown into blocks for the native Qt document preview."""

from dataclasses import dataclass

from markdown_it import MarkdownIt


@dataclass(frozen=True)
class MarkdownBlock:
    kind: str
    content: str = ''
    level: int = 0
    rows: tuple[tuple[str, ...], ...] = ()
    language: str = ''


def parse_markdown_blocks(source: str) -> list[MarkdownBlock]:
    # HTML from documents is treated as text, as in the export renderer.
    parser = MarkdownIt('js-default', {'html': False})
    tokens = parser.parse(source)
    blocks = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type in ('fence', 'code_block'):
            blocks.append(MarkdownBlock('code', token.content, language=token.info.strip()))
            index += 1
        elif token.type == 'heading_open':
            inline = tokens[index + 1]
            blocks.append(MarkdownBlock('heading', parser.renderer.renderInline(
                inline.children or [], parser.options, {}), level=int(token.tag[1:])))
            index += 3
        elif token.type == 'table_open':
            rows, cells = [], []
            index += 1
            while index < len(tokens) and tokens[index].type != 'table_close':
                current = tokens[index]
                if current.type == 'tr_open':
                    cells = []
                elif current.type == 'inline':
                    cells.append(parser.renderer.renderInline(current.children or [], parser.options, {}))
                elif current.type == 'tr_close':
                    rows.append(tuple(cells))
                index += 1
            blocks.append(MarkdownBlock('table', rows=tuple(rows)))
            index += 1
        elif token.type == 'hr':
            blocks.append(MarkdownBlock('rule'))
            index += 1
        else:
            # Keep a complete top-level paragraph, list or quote together.
            start = index
            index += 1
            if token.nesting == 1:
                depth = 1
                while index < len(tokens) and depth:
                    depth += tokens[index].nesting
                    index += 1
            blocks.append(MarkdownBlock('text', parser.renderer.render(
                tokens[start:index], parser.options, {})))
    return blocks
