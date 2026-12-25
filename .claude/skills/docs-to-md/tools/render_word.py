#!/usr/bin/env python3
"""
Render canonical (flat blocks[]) IR to Markdown.

Used for both Word (parse_word) and PDF (parse_pdf) IR, which share the
same canonical schema. Excel's nested IR is rendered by render_excel.
"""

import io
import json
import sys
from pathlib import Path
from typing import Dict, Any


def render_ir(ir: Dict[str, Any]) -> str:
    """
    Render IR to Markdown
    
    Args:
        ir: IR dictionary
        
    Returns:
        Markdown string
    """
    lines = []
    
    for block in ir.get("blocks", []):
        block_type = block.get("type", "unknown")
        
        if block_type == "heading":
            lines.extend(render_heading(block))
        elif block_type == "paragraph":
            lines.extend(render_paragraph(block))
        elif block_type == "table":
            lines.extend(render_table(block))
        elif block_type == "list":
            lines.extend(render_list(block))
        elif block_type == "code":
            lines.extend(render_code(block))
        elif block_type == "image":
            lines.extend(render_image(block))
        else:
            lines.append(f"<!-- Unknown block type: {block_type} -->")
    
    return "\n".join(lines)


def render_heading(block: Dict[str, Any]) -> list:
    """Render heading block"""
    level = block.get("level", 1)
    content = block.get("content", "")
    prefix = "#" * level
    return [f"{prefix} {content}", ""]


def render_paragraph(block: Dict[str, Any]) -> list:
    """Render paragraph block"""
    content = block.get("content", "")
    formatting = block.get("formatting", {})
    
    # Apply formatting
    if formatting.get("bold"):
        content = f"**{content}**"
    if formatting.get("italic"):
        content = f"*{content}*"
    if formatting.get("strikethrough"):
        content = f"~~{content}~~"
    if formatting.get("underline"):
        content = f"<u>{content}</u>"
    
    return [content, ""]


def render_table(block: Dict[str, Any]) -> list:
    """Render table block"""
    headers = block.get("headers", [])
    rows = block.get("rows", [])
    
    if not headers:
        return []
    
    lines = []
    
    # Escape table cells
    headers_escaped = [escape_table_cell(h) for h in headers]
    
    # Header row
    lines.append("| " + " | ".join(headers_escaped) + " |")
    
    # Separator row
    lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
    
    # Data rows
    for row in rows:
        row_escaped = [escape_table_cell(cell) for cell in row]
        lines.append("| " + " | ".join(row_escaped) + " |")
    
    lines.append("")
    return lines


def render_list(block: Dict[str, Any]) -> list:
    """Render list block"""
    items = block.get("items", [])
    ordered = block.get("ordered", False)
    
    lines = []
    for i, item in enumerate(items):
        # Leading spaces mark nesting (PowerPoint bullet levels).
        text = item.lstrip(" ")
        indent = " " * (len(item) - len(text))
        if ordered:
            lines.append(f"{indent}{i + 1}. {text}")
        else:
            lines.append(f"{indent}- {text}")
    
    lines.append("")
    return lines


def render_code(block: Dict[str, Any]) -> list:
    """Render code block"""
    content = block.get("content", "")
    language = block.get("language", "")
    
    lines = []
    lines.append(f"```{language}")
    lines.append(content)
    lines.append("```")
    lines.append("")
    return lines


def render_image(block: Dict[str, Any]) -> list:
    """Render image block"""
    from urllib.parse import quote
    image_path = block.get("image_path", "")
    caption = block.get("caption", "")

    if not image_path:
        # Placeholder for unextracted images
        return ["> *[Word: image not extracted]*", ""]

    # ":" stays: Excel shape paths are absolute, with a drive letter.
    encoded = quote(image_path.replace("\\", "/"), safe="/:")
    if caption:
        return [f"![{caption}]({encoded})", ""]
    return [f"![]({encoded})", ""]


def escape_table_cell(text: str) -> str:
    """Escape special characters in table cells"""
    text = text.replace("|", "\\|")
    text = text.replace("`", "\\`")
    text = text.replace("*", "\\*")
    text = text.replace("_", "\\_")
    text = text.replace("<", "\\<")
    text = text.replace("\n", "<br>")
    return text


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python render_word.py <ir.json>", file=sys.stderr)
        sys.exit(1)

    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    
    ir_path = Path(sys.argv[1])
    with open(ir_path, 'r', encoding='utf-8') as f:
        ir = json.load(f)
    
    md = render_ir(ir)
    print(md)
