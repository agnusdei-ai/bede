"""Run Bede's proposal reading over the constructed reference set with the
installation's own routed model, and report the consistency check.

Run by hand, against a configured model (it makes real model calls):

    cd homeschool-api && python scripts/essay_reference_check.py

Nothing is stored. The pieces are constructed, not human-scored; see
docs/ESSAY_STUDIO.md, "Reference set".
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main() -> int:
    from core.config import settings
    from services import ai_service, essay_reference, essay_studio as es
    from services.practice.extract import _text_of

    ref = essay_reference.load()
    proposals = {}
    for piece in ref["pieces"]:
        draft = {"exercise": piece["exercise"], "text": piece["text"], "prompt": ""}
        try:
            response = await ai_service._client.messages.create(
                model=settings.tutor_model, max_tokens=700, temperature=0,
                system=es.proposal_system_prompt(piece["exercise"], piece["band"]),
                messages=[{"role": "user", "content": [{"type": "text", "text": es.proposal_user_message(draft)}]}])
            proposals[piece["id"]] = es.clean_proposal(es.parse_model_json(_text_of(response)), draft=draft,
                                                       band=piece["band"])
        except Exception as exc:
            print(f"{piece['id']}: unusable reading ({type(exc).__name__})")
    result = essay_reference.check(proposals, ref)
    print(json.dumps(result, indent=2))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
