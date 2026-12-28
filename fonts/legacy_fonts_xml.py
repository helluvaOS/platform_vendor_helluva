#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 The helluvaOS Project and Co.
"""Put our sans-serif family into fonts.xml.

The web engine reads fonts.xml, and not the fonts of the product partition. It keeps the first
sans-serif family, and it looks for the font files relative to /system/fonts. The family of AOSP
becomes the first fallback, for characters that our font does not have.
"""
import argparse
import copy
import xml.etree.ElementTree as ET

PRODUCT_FONTS = "../../product/fonts/"


def sans_serif(root, path):
    found = [f for f in root.findall("family") if f.get("name") == "sans-serif"]
    if len(found) != 1:
        raise SystemExit(f"{path}: expected one sans-serif family, found {len(found)}")
    return found[0]


def styles(family):
    return sorted((font.get("weight"), font.get("style")) for font in family.findall("font"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fonts", required=True, help="fonts.xml of AOSP")
    parser.add_argument("--customization", required=True, help="our fonts_customization.xml")
    parser.add_argument("-o", "--output", required=True)
    args = parser.parse_args()

    tree = ET.parse(args.fonts)
    root = tree.getroot()
    target = sans_serif(root, args.fonts)
    source = sans_serif(ET.parse(args.customization).getroot(), args.customization)
    if styles(target) != styles(source):
        raise SystemExit("The two sans-serif families do not have the same weights and styles")

    fallback = ET.Element("family")
    fallback.extend(copy.deepcopy(target.findall("font")))
    first = next(i for i, e in enumerate(root) if e.tag == "family" and not e.get("name"))
    root.insert(first, fallback)

    for font in target.findall("font"):
        target.remove(font)
    for font in source.findall("font"):
        font.text = PRODUCT_FONTS + font.text.strip()
        target.append(font)

    ET.indent(tree)
    tree.write(args.output, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    main()
