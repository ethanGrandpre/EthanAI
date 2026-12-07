"""Render common MathML structures in Qt's rich-text subset."""

import re
import xml.etree.ElementTree as ET

from latex2mathml.converter import convert
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor
from markdown.util import AtomicString


def node(tag, text=None, children=None, **attrs):
    element = ET.Element(tag, attrs)
    if text:
        element.text = AtomicString(text)
    if children:
        element.extend(children)
    return element


def display(element):
    tag = element.tag.rsplit("}", 1)[-1]
    children = [display(child) for child in element]
    if tag in {"msup", "msub", "msubsup"} and len(children) in {2, 3}:
        sub = [node("sub", children=[children[1]])] if tag != "msup" else []
        sup = [node("sup", children=[children[-1]])] if tag != "msub" else []
        return node("span", children=[children[0], *sub, *sup])
    if tag == "mfrac" and len(children) == 2:
        return node("span", children=[node("span", "("), children[0], node("span", ") ⁄ ("),
                                      children[1], node("span", ")")])
    if tag in {"msqrt", "mroot"} and children:
        root = [node("sup", children=[children[-1]])] if tag == "mroot" else []
        contents = children[:1] if tag == "mroot" else children
        return node("span", children=[*root, node("span", "√("), *contents, node("span", ")")])
    if tag == "mi" and not children:
        return node("i", element.text)
    if tag == "mo" and element.text:
        return node("span", " " + element.text + " ")
    if tag == "mspace":
        return node("span", " ")
    if tag in {"mover", "munder"} and len(children) == 2:
        return node("span", children=[children[0], node("sup" if tag == "mover" else "sub", children=children[1:])])
    if tag in {"mtd", "mtr", "mtable"}:
        return node({"mtd": "td", "mtr": "tr", "mtable": "table"}[tag], element.text, children)
    return node("span", element.text, children)


class Formula(InlineProcessor):
    def handleMatch(self, match, data):
        source = (match[1] or match[2]).strip()
        try:
            if len(source) > 3000:
                raise ValueError("Formula exceeds the display limit.")
            rendered = display(ET.fromstring(convert(source)))
        except Exception:
            rendered = node("code", source)
        rendered.set("style", "font-family:'Cambria Math', 'DejaVu Sans'; font-size:110%;")
        return rendered, match.start(0), match.end(0)


class Math(Extension):
    def extendMarkdown(self, md):
        pattern = r"(?<!\\)\$\$([\s\S]+?)\$\$|(?<![\\\w$])\$([^\s$\n][^$\n]*?)\$(?!\d)"
        md.inlinePatterns.register(Formula(pattern, md), "math", 175)
