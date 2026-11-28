---
name: draft
description: Draft application answers from a screenshot or pasted prompts, brief direction, and relevant past applications in Google Drive.
---

# Draft application answers

Use the attached application and the user's direction: $ARGUMENTS

1. Read each visible question, subquestion, and word or character limit. Keep the form order. If one field is cropped, finish the readable fields and identify what is missing.
2. Search connected Google Drive for relevant previous applications, writing samples, and the current résumé. Start in the applications folder if the user supplied one. Open the documents before using them. If Drive is unavailable, work from the material the user supplied and identify any missing facts.
3. Draft each answer in the user's voice. Follow their chosen angle and use concrete examples. Keep the tone warm, direct, and professional. Avoid em dashes. Preserve distinctions between individual contributions and team outcomes, and between completed work and future goals. Ask a focused question if a missing detail materially changes an answer.
4. Use Emulate for each prose answer when EMULATE_API_KEY is available. Send only the answer text. POST JSON to https://www.tryemulate.ai/v1/humanize with bearer authentication and Content-Type application/json. Use a payload with `text` set to the draft and `style` set to `{"tone":"warm","formality":"balanced"}`. Read the returned rewrite. If the service fails or the result is unclear, retain the original and report that status.
5. Check the rewritten answer against the source documents and the prompt. Correct factual drift and restore the user's intended meaning. Count the final answer using the form's unit, including spaces for character limits unless the form says otherwise. Revise until it fits.
6. Score the exact final text using the Python package `pangram-sdk` and the PANGRAM_API_KEY environment variable. Call `Pangram().predict(answer, public_dashboard_link=False)` after importing `Pangram` from `pangram`. On `STAGE_SUCCESS`, report `fraction_human` as a percentage and whether the raw value meets 0.95. If the answer changes, count and score it again. If a provider is unavailable or the response is too short to score, mark it unscored.
7. Return each prompt and its paste-ready answer. Put counts, Pangram results, source titles, and unresolved questions in separate review notes. Leave submission to the user.

Keep API keys in environment variables. Keep private source documents, provider responses, and temporary drafts out of the repository.
