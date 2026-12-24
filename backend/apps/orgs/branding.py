"""Color de marca (fase 12e): contraste WCAG 2.x. Espejo en frontend/src/org/contraste.ts;
spec/contrast-vectors.json comprueba que coinciden."""

# --muro-texto-2: el texto más tenue que va sobre el muro. Si se lee sobre el color, todo se lee.
TEXT_ON_BRAND = "#e4dcf3"
AA = 4.5


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def meets_aa(hex_color: str) -> bool:
    return contrast(hex_color, TEXT_ON_BRAND) >= AA
