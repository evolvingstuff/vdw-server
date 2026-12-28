"""One isolated PDF extraction. Input and output travel over pipes, never through the database."""

import io
import json
import logging
import sys


def extract():
    # Apply limits inside the child, never in a threaded web worker.
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    from pypdf import PdfReader
    logging.disable(logging.CRITICAL)
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted and not reader.decrypt(''):
        return {'error': 'This PDF requires a password.'}
    if len(reader.pages) > 300:
        return {'error': 'This PDF exceeds the 300-page reading limit.'}

    pages = []
    size = 0
    for page in reader.pages:
        text = (page.extract_text() or '').replace('\x00', '').strip()
        size += len(text.encode('utf-8'))
        if size > 2 * 1024**2:
            return {'error': 'This PDF exceeds the 2 MiB extracted text limit.'}
        pages.append(text)
    if not any(pages):
        return {'error': 'No readable text found. This PDF may be scanned and require OCR.'}
    return {'pages': pages}


if __name__ == '__main__':
    try:
        result = extract()
    except Exception:
        # Do not return parser diagnostics or paths as document content.
        result = {'error': 'Could not extract text from this PDF.'}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
