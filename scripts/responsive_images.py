"""Build local, smaller copies of the logo or selected archive images. No downloads."""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from pages import article_images

LOGO_WIDTHS = (122, 171, 244, 342, 594)
CHART_WIDTHS = (480, 800, 1200)


def scale(image, width, kind):
    height = max(1, round(image.height * width / image.width))
    scaled = image.resize((width, height), Image.Resampling.LANCZOS)
    out = BytesIO()
    if kind == 'JPEG':
        scaled.convert('RGB').save(out, kind, quality=90, subsampling=0, optimize=True)
    else:
        scaled.save(out, kind, optimize=True, lossless=True, method=6)
    return out.getvalue()


def logo():
    with Image.open(article_images.IMAGES / 'logo.png') as original:
        for width in LOGO_WIDTHS:
            output = article_images.IMAGES / f'logo-{width}.webp'
            output.write_bytes(scale(original, width, 'WEBP'))
            print(output.name, output.stat().st_size, 'bytes')


def build_chart(folder, key, output):
    """Only process an explicitly selected, measured attachment from a local mirror."""
    expected = article_images.image_sizes().get(key)
    path = (folder / key).resolve()
    if not expected or not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f'Expected a known, local attachment: {key}')
    with Image.open(path, formats=('PNG', 'JPEG', 'WEBP', 'GIF')) as original:
        if (original.format == 'GIF' or getattr(original, 'is_animated', False)
                or original.width * original.height > 24000000 or original.info.get('icc_profile')):
            return []
        image = ImageOps.exif_transpose(original)
        if list(image.size) != expected:
            raise ValueError(f'Size differs from image_sizes.json: {key}')
        kind = original.format
        suffix = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}[kind]
        if image.mode == 'P':
            image = image.convert('RGBA')
        if image.mode not in ('RGB', 'RGBA', 'L', 'LA'):
            return []
        saved = []
        for width in CHART_WIDTHS:
            if width >= image.width:
                continue
            content = scale(image, width, kind)
            if len(content) >= path.stat().st_size * 0.85:
                continue
            digest = sha256(content).hexdigest()[:16]
            name = f'{article_images.variant_id(key)}-{width}-{digest}.{suffix}'
            output.mkdir(parents=True, exist_ok=True)
            (output / name).write_bytes(content)
            saved.append(name)
        return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logo', action='store_true')
    parser.add_argument('--attachments', type=Path, help='Local copy of the attachments directory')
    parser.add_argument('keys', nargs='*', help='Exact public attachment keys, e.g. jpg/example.jpg')
    args = parser.parse_args()
    if bool(args.attachments) != bool(args.keys) or not (args.logo or args.keys):
        parser.error('Choose --logo or supply --attachments and at least one key')
    if args.logo:
        logo()
    for key in args.keys:
        try:
            saved = build_chart(args.attachments, key, article_images.IMAGES / 'responsive')
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            parser.error(str(error))
        print(key, ', '.join(saved) or 'No eligible smaller copies')


if __name__ == '__main__':
    main()
