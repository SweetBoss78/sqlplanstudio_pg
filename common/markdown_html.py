"""Render local Markdown as HTML with collapsible heading sections."""

import html
import base64

from markdown_it import MarkdownIt

from .i18n import msg


_STYLE = """
body { margin: 18px; color: #24344b; background: white;
       font: 14px/1.65 'Segoe UI', 'Malgun Gothic', sans-serif; }
summary { cursor: pointer; padding: 7px 10px; font-weight: 600; }
hr { border: 0; border-top: 1px solid #dce3ec; margin: 22px 0 12px; }
details { margin: 12px 0; }
.section-body { padding: 0 10px; }
table { border-collapse: collapse; font-size: 13px; }
th, td { border: 1px solid #dce3ec; padding: 6px 10px; white-space: nowrap; }
th { background: #f3f6fa; }
.table-scroll { overflow-x: auto; }
pre { overflow-x: auto; padding: 12px; background: #f6f8fb; border-radius: 4px; }
code { font-family: Consolas, 'D2Coding', monospace; }
code.numbered-code { display: block; white-space: normal; }
.code-line { display: block; white-space: pre; }
.code-line::before { content: attr(data-line); display: inline-block;
    width: calc(var(--line-digits) * 1ch + 1ch); text-align: right;
    padding-right: 12px; margin-right: 12px; border-right: 1px solid #dce3ec;
    color: #8a97a8; user-select: none; }
::highlight(matched-word) { background-color: #fff0a8; color: #183153; }
.copy-source { position: relative; }
.copy-source > .copy-button { position: absolute; top: 6px; right: 6px; }
.copy-button { font: 9.5pt 'Segoe UI', 'Malgun Gothic', sans-serif; padding: 3px 12px; cursor: pointer;
    color: #24344b; background: white; border: 1px solid #b9c5d4; border-radius: 4px; user-select: none; }
.copy-button:hover { background: #eef3f9; }
.copy-button.done { color: #14692b; border-color: #14692b; }
.copy-button.failed { color: #b3261e; border-color: #b3261e; }
@media print { .copy-button { display: none; } }
"""

_SCRIPT = r"""
window.dbforgeFoldAll = function(open) {
    document.querySelectorAll('details').forEach(section => section.open = open);
};
window.dbforgeHighlight = function(word) {
    CSS.highlights.delete('matched-word');
    if (!word) return;
    const matches = new Highlight();
    const walker = document.createTreeWalker(document.querySelector('article'), NodeFilter.SHOW_TEXT);
    const isWord = character => !!character && /[\p{L}\p{N}_]/u.test(character);
    let node;
    while ((node = walker.nextNode())) {
        const text = node.textContent;
        let offset = 0, start;
        while ((start = text.indexOf(word, offset)) !== -1) {
            const end = start + word.length;
            if (!isWord(text[start - 1]) && !isWord(text[end])) {
                const range = new Range();
                range.setStart(node, start);
                range.setEnd(node, end);
                matches.add(range);
            }
            offset = end;
        }
    }
    CSS.highlights.set('matched-word', matches);
};
document.addEventListener('click', async function(event) {
    const button = event.target.closest('.copy-button');
    if (!button) return;
    // Line numbers and change marks are drawn by CSS, so they are not part of the text.
    const text = [...button.closest('.copy-source').querySelectorAll('.code-line, .diff-line:not(.none)')]
        .map(line => line.textContent).join('\n');
    let copied = false;
    try {
        await navigator.clipboard.writeText(text);
        copied = true;
    } catch {
        const area = document.createElement('textarea');
        area.value = text;
        area.style.cssText = 'position:fixed;opacity:0';
        document.body.append(area);
        area.select();
        copied = document.execCommand('copy');
        area.remove();
        button.focus();
    }
    button.classList.remove('done', 'failed');
    button.classList.add(copied ? 'done' : 'failed');
    button.textContent = copied ? button.dataset.done : button.dataset.failed;
    clearTimeout(button.timer);
    button.timer = setTimeout(() => {
        button.classList.remove('done', 'failed');
        button.textContent = button.dataset.label;
    }, 1800);
});
document.addEventListener('dblclick', function() {
    const word = window.getSelection().toString().trim();
    console.log('DBFORGE_WORD:' + JSON.stringify(word));
});
"""


def copy_button(name: str = '') -> str:
    """Copies the code lines of the enclosing .copy-source element."""
    label, done, failed = (html.escape(text) for text in (msg('복사'), msg('복사됨'), msg('복사 실패')))
    described = html.escape(f'{name} {msg("복사")}'.strip())
    return (f'<button type="button" class="copy-button" data-label="{label}" data-done="{done}" '
            f'data-failed="{failed}" title="{described}">{label}</button>')


def _numbered_fence(tokens, index, options, env) -> str:
    lines = tokens[index].content.removesuffix("\n").split("\n")
    numbered = "\n".join(
        f'<span class="code-line" data-line="{number}">{html.escape(line)}</span>'
        for number, line in enumerate(lines, 1)
    )
    digits = len(str(len(lines)))
    button = copy_button() if tokens[index].content.strip() else ''
    return (f'<div class="copy-source">{button}<pre><code class="numbered-code" style="--line-digits: {digits}">'
            f'{numbered}</code></pre></div>\n')


def markdown_theme_css(colors) -> str:
    """Live Preview overrides; exports without a palette keep the white style."""
    c = colors
    rgb = [int(c['panel'][i:i + 2], 16) for i in (1, 3, 5)]
    scheme = 'dark' if sum(rgb) < 384 else 'light'
    return f'''
:root {{ color-scheme: {scheme}; }}
body {{ color: {c['text']}; background: {c['panel']}; }}
hr, th, td, .code-line::before {{ border-color: {c['border']}; }}
th {{ background: {c['header']}; }}
pre {{ background: {c['input']}; color: {c['text']}; }}
.code-line::before {{ color: {c['secondary']}; }}
a {{ color: {c['accent']}; }}
::selection {{ background: {c['selection']}; color: {c['text']}; }}
::highlight(matched-word) {{ background-color: {c['match_bg']}; color: {c['match_text']}; }}
'''


def markdown_html(markdown: str, *, embed_source: bool = False, colors=None,
                  source: str | None = None, style: str = '') -> str:
    """source replaces the embedded Markdown when the shown document was rearranged."""
    from .ui_fonts import font_css
    typography = font_css()
    renderer = MarkdownIt("js-default")
    renderer.renderer.rules["fence"] = _numbered_fence
    tokens = renderer.parse(markdown)
    pieces, levels = [], []
    start = index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type == "hr" and token.level == 0:
            pieces.append(renderer.renderer.render(tokens[start:index], renderer.options, {}))
            while levels:
                pieces.append("</div></details>")
                levels.pop()
            pieces.append(renderer.renderer.render(tokens[index:index + 1], renderer.options, {}))
            index += 1
            start = index
            continue
        if token.type == "heading_open" and token.level == 0:
            pieces.append(renderer.renderer.render(tokens[start:index], renderer.options, {}))
            level = int(token.tag[1:])
            while levels and levels[-1] >= level:
                pieces.append("</div></details>")
                levels.pop()
            if level >= 2:
                title = renderer.renderer.renderInline(tokens[index + 1].children or [], renderer.options, {})
                pieces.append(f"<details open><summary>{title}</summary><div class='section-body'>")
                levels.append(level)
            else:
                pieces.append(renderer.renderer.render(tokens[index:index + 3], renderer.options, {}))
            index += 3
            start = index
        else:
            index += 1
    pieces.append(renderer.renderer.render(tokens[start:], renderer.options, {}))
    pieces.extend("</div></details>" for _ in levels)
    body = "".join(pieces).replace("<table>", '<div class="table-scroll"><table>').replace("</table>", "</table></div>")
    source_meta = (
        '<meta name="sqlplanstudio-markdown" content="'
        + base64.b64encode((markdown if source is None else source).encode("utf-8")).decode("ascii") + '">'
        if embed_source else ""
    )
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; '
        'style-src &#39;unsafe-inline&#39;; script-src &#39;unsafe-inline&#39;; '
        'img-src data:; base-uri &#39;none&#39;; form-action &#39;none&#39;">'
        f"{source_meta}<style>{_STYLE}{style}</style><style id='dbforge-theme'>{markdown_theme_css(colors) if colors else ''}</style><style id='dbforge-fonts'>{typography}</style></head><body><article>{body}</article>"
        f"<script>{_SCRIPT}</script></body></html>"
    )
