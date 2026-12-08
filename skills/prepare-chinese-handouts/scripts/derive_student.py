#!/usr/bin/env python3
"""Preview teacher-only paragraph shading and derive a new student DOCX."""
import argparse
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from lxml import etree


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAIN = "word/document.xml"
# Limit automatic edits to standalone stage titles, with an optional topic prefix.
STAGE = re.compile(r"(?:(?P<prefix>[^。！？\n]{1,60}?)[ \t]*[-－—·｜|][ \t]*)?课(?P<stage>[前中后])练解析")
STRUCTURAL_TAGS = {
    W + name for name in (
        "sectPr", "br", "drawing", "pict", "object", "bookmarkStart", "bookmarkEnd",
        "commentRangeStart", "commentRangeEnd", "commentReference",
        "footnoteReference", "endnoteReference", "fldChar", "instrText",
        "ins", "del", "moveFrom", "moveTo", "sdt",
    )
}


def text_of(paragraph):
    return "".join(node.text or "" for node in paragraph.iter(W + "t"))


def direct_fill(paragraph):
    shade = paragraph.find(f"{W}pPr/{W}shd")
    if shade is None or shade.get(W + "val") == "nil" or shade.get(W + "themeFill"):
        return None
    color = shade.get(W + "fill", "").upper()
    return color if re.fullmatch(r"[0-9A-F]{6}", color) else None


def strip_suffix(paragraph):
    left = len("解析")
    for node in reversed(list(paragraph.iter(W + "t"))):
        value = node.text or ""
        take = min(len(value), left)
        if take:
            node.text = value[:-take]
            left -= take
        if not left:
            return
    raise ValueError("阶段标题内容异常。")


def plan(document, wanted, keep):
    body = document.find(W + "body")
    if body is None:
        raise ValueError("未找到 Word 正文。")
    selected, titles, issues = {}, {}, []
    paragraphs = list(body.findall(W + "p"))
    print("段号为 Word 正文的顶层段序，包含空段。")
    for number, paragraph in enumerate(paragraphs, 1):
        color = direct_fill(paragraph)
        label = text_of(paragraph)
        if color and (not wanted or color in wanted):
            print(f"段 {number:>3}  {color}  {label[:90]}")
            selected[number] = paragraph
        match = STAGE.fullmatch(label)
        if match:
            titles.setdefault((match['prefix'] or '', match['stage']), []).append(paragraph)
            print(f"题头 {number:>2}  {label}")
    unknown = keep - selected.keys()
    if unknown:
        raise ValueError(f"--keep 中的段号未列入所选底色：{sorted(unknown)}")
    for number in keep:
        del selected[number]
    for number, paragraph in selected.items():
        if any(node.tag in STRUCTURAL_TAGS for node in paragraph.iter()):
            issues.append(f"段 {number} 含分页、字段、引用、修订或其他需保留的 Word 结构。")
    for paragraph in document.iter(W + "p"):
        if paragraph.getparent() is not body and direct_fill(paragraph) in wanted:
            issues.append("表格或其他嵌套结构中也有相同的段落底色，请单独处理该结构。")
            break
    if any(len(paras) > 1 for paras in titles.values()):
        issues.append("出现重复阶段题头，请检查教师稿中的目录或重复标题。")
    heading_paragraphs = [p for group in titles.values() for p in group]
    if set(selected.values()).intersection(heading_paragraphs):
        issues.append("阶段题头与答案底色相同，请用 --keep 保留相应的题头。")
    return list(selected.values()), heading_paragraphs, issues


def write_copy(original, dest, xml):
    # Link the completed temp file into place to prevent overwriting an existing file.
    with NamedTemporaryFile(dir=dest.parent, prefix=".student-", delete=False) as temp:
        temp_name = temp.name
    try:
        with ZipFile(temp_name, "w") as result:
            result.comment = original.comment
            for entry in original.infolist():
                data = xml if entry.filename == MAIN else original.read(entry)
                result.writestr(entry, data)
        with ZipFile(temp_name) as result:
            if result.testzip() is not None:
                raise ValueError("生成的 Word 文件未通过完整性检查。")
        os.link(temp_name, dest)
    finally:
        os.unlink(temp_name)


def run(args):
    colors = {color.upper() for color in args.fill}
    if any(not re.fullmatch(r"[0-9A-F]{6}", color) for color in colors):
        raise ValueError("--fill 应为六位 RGB 色值，例如 F2F2F2。")
    if args.output and not colors:
        raise ValueError("请先预览段落，再用 --fill 指定已核对的教师专用底色。")
    parse = etree.XMLParser(resolve_entities=False, no_network=True)
    with ZipFile(args.teacher) as package:
        document = etree.fromstring(package.read(MAIN), parser=parse)
        removed, titles, issues = plan(document, colors, set(args.keep))
        print(f"所选删除段 {len(removed)} 个，阶段题头 {len(titles)} 个。")
        if any("comments" in n.lower() for n in package.namelist()) or any(
            el.tag in {W + "ins", W + "del", W + "moveFrom", W + "moveTo"}
            for el in document.iter()
        ):
            issues.append("文档含批注或未处理的修订，请先在教师稿副本中处理。")
        if issues:
            print("\n".join(issues), file=sys.stderr)
        if not args.output:
            return
        if issues:
            raise ValueError("存在待核对的结构，请处理后重新派生。")
        if not removed:
            raise ValueError("没有可删除的段落，请核对底色或改用适合该母版的方法。")
        for paragraph in removed:
            paragraph.getparent().remove(paragraph)
        for title in titles:
            strip_suffix(title)
        xml = etree.tostring(document.getroottree(), encoding="UTF-8", xml_declaration=True,
                             standalone=document.getroottree().docinfo.standalone)
        write_copy(package, args.output, xml)
    print(f"已生成 {args.output}。请核对公共内容、其他标记的解析以及打印分页。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("teacher", type=Path, help="教师定稿 DOCX")
    parser.add_argument("--fill", action="append", default=[], help="直接段落底色 RGB，可重复指定")
    parser.add_argument("--keep", type=int, action="append", default=[], help="保留同色的公共段号，可重复指定")
    parser.add_argument("--output", type=Path, help="新学生版 DOCX 路径；省略时只预览")
    try:
        run(parser.parse_args())
    except (OSError, KeyError, BadZipFile, ValueError, etree.XMLSyntaxError) as error:
        parser.exit(1, f"无法完成：{error}\n")


if __name__ == "__main__":
    main()
