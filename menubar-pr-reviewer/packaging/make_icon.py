"""Draws PRReviewer.icns: the menu bar's glasses (SF Symbol "eyeglasses") in white on an orange rounded square.

Run it only to change the icon, then commit the result:

    .venv/bin/python packaging/make_icon.py
"""
import os
import subprocess
import sys
import tempfile

from AppKit import (
    NSBezierPath,
    NSBitmapImageRep,
    NSColor,
    NSCompositingOperationSourceIn,
    NSGradient,
    NSGraphicsContext,
    NSImage,
    NSImageSymbolConfiguration,
    NSPNGFileType,
    NSRectFillUsingOperation,
)
from Foundation import NSMakeRect, NSMakeSize

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PRReviewer.icns")
SIZES = (16, 32, 128, 256, 512)  # each also at 2x


def draw(pixels):
    """The icon as a pixels x pixels PNG, as bytes."""
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, pixels, pixels, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))

    margin = pixels * 0.0977  # macOS icons leave a margin around the square
    body = NSMakeRect(margin, margin, pixels - 2 * margin, pixels - 2 * margin)
    square = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(body, body.size.width * 0.225, body.size.width * 0.225)
    NSGradient.alloc().initWithStartingColor_endingColor_(
        NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 0.68, 0.20, 1.0),
        NSColor.colorWithSRGBRed_green_blue_alpha_(0.95, 0.45, 0.05, 1.0),
    ).drawInBezierPath_angle_(square, -90)

    symbol = NSImage.imageWithSystemSymbolName_accessibilityDescription_("eyeglasses", None)
    symbol = symbol.imageWithSymbolConfiguration_(
        NSImageSymbolConfiguration.configurationWithPointSize_weight_scale_(body.size.width * 0.31, 5, 3))
    size = symbol.size()
    white = NSImage.alloc().initWithSize_(size)  # the symbol's shape filled with white
    white.lockFocus()
    symbol.drawAtPoint_fromRect_operation_fraction_((0, 0), NSMakeRect(0, 0, size.width, size.height), 1, 1.0)
    NSColor.whiteColor().set()
    NSRectFillUsingOperation(NSMakeRect(0, 0, size.width, size.height), NSCompositingOperationSourceIn)
    white.unlockFocus()
    white.drawInRect_(NSMakeRect(pixels / 2 - size.width / 2, pixels / 2 - size.height / 2, size.width, size.height))

    NSGraphicsContext.restoreGraphicsState()
    return bytes(rep.representationUsingType_properties_(NSPNGFileType, None))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        iconset = os.path.join(tmp, "PRReviewer.iconset")
        os.mkdir(iconset)
        for size in SIZES:
            for scale in (1, 2):
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                with open(os.path.join(iconset, name), "wb") as f:
                    f.write(draw(size * scale))
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", OUT], check=True)
    print(OUT)


if __name__ == "__main__":
    sys.exit(main())
