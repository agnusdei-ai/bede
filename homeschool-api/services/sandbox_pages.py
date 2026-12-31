"""
A parent's pages for Ask Bede.

This is Practice Coach's upload path (services/practice/): every file is checked
by its bytes, scanned when a scanner is set, rebuilt, and passed by the content
check before any model reads it. The pages are then copied out as text. Nothing
is stored, and the text goes only where the parent agreed the pages could go.
"""
from models.schemas import SANDBOX_PAGE_TEXT_MAX, SandboxPagesRequest
from services.practice import extract, generate

# Rendered pages in one upload. A PDF counts page by page.
MAX_PAGES = 12

class TooManyPages(ValueError):
    pass


async def read_pages(req: SandboxPagesRequest) -> tuple[str, int]:
    """(text, pages read). Consent and routing are settled before anything is parsed."""
    client = extract._choose_client(req)

    def on_total(total: int) -> None:
        if total > MAX_PAGES:
            raise TooManyPages(f"Ask Bede reads up to {MAX_PAGES} pages at a time. This upload has {total}.")

    parts: list[str] = []
    page = 1
    async for group in extract.screened_page_groups(client, [p.data for p in req.pages], on_total):
        parts.append(await generate._transcribe(client, group, page, all_text=True))
        page += len(group)
    return "\n\n".join(parts)[:SANDBOX_PAGE_TEXT_MAX], page - 1
