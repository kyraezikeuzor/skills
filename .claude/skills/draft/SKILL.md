---
name: draft
description: Draft application answers from screenshots or pasted prompts using Kyra's experiences and past writing.
---

# Draft application answers

Use the application and Kyra's direction: $ARGUMENTS

Emulate writes each answer from a short prompt Claude prepares; Claude checks it as a hiring reader, edits it surgically, and scores it once.

1. Read each prompt and its limit. Read experiences.md, voice.md, and previous.md beside this file. Use any additional writing Kyra supplies in the session. When the full original MINGLE passage is relevant, look for it in Kyra's private ~/.claude/kyra-writing-voice.md if available. Treat unlabeled experience summaries as notes. Consult Drive only for specific missing evidence; if an excerpt Kyra names is not in these files, find it in Drive and open the document.
2. Choose the experience Kyra requested or the one that fits the question. For research, begin with her two summers at Rice. Pick one or two relevant verbatim excerpts of her writing. For a hiring-team message, also pick one verified responsibility from the posting to connect to a documented interest or skill. Ask only about unknown personal facts or commitments that materially affect accuracy.
3. If the field calls for fewer than 50 words, draft it locally (see "Local drafting") and skip to step 6.
4. Build an Emulate prompt under 4,000 characters with:
   - the exact application question and the form limit;
   - the one or two verbatim excerpts, quoted and labeled as Kyra's own words;
   - for a hiring-team message, the posting responsibility, quoted;
   - a short instruction about what connects them and what the answer must cover;
   - a request for a first-person answer in Kyra's voice, with no em dashes and no facts beyond the excerpts.

   Include only the context a hiring reader needs; leave out unrelated projects and private background.
5. When EMULATE_API_KEY is set, POST JSON with `prompt` and `words` (the target word count) to https://www.emulate.so/v1/write. Use curl (Python's bundled certificates fail here), passing the bearer token and Content-Type application/json through a header file such as `-H @<(printf ...)` so the key stays out of the command line. Use the response's `text` as the candidate answer. If Emulate is unavailable or returns no usable `text`, draft locally instead.
6. Interviewer read. Read each answer once as a hiring-team member seeing it for the first time, with only the posting, the exact question, and that answer. Judge each answer on its own, even when the application has several fields. Assume the reader has never seen the guides or past applications and knows nothing about Kyra's projects or family. Ask:
   - Can I tell how this answers every part of the prompt?
   - Where would I pause and ask "What is that?" or "How did we get here?"
   - Which sentence could I remove without losing anything the hiring team needs to understand?

   Check every fact against the excerpts and sources. Cut tangents and anything unsupported. Keep a cultural or personal detail when it helps explain the project, motivation, or outcome; if it needs a new backstory to justify it, cut it. Edit as "Editing Emulate text" describes. If a fix needs a new sentence, send a revised prompt to step 5 once more and repeat this read. A high Pangram score never skips this step.
7. Check voice, factual scope, and length. Preserve individual and team credit. Use the form's unit for counts. Skip em dashes. Finish editing before scoring.
8. Score the exact final answer once with Pangram when configured. Use the installed SDK and a private result. Report the returned fraction_human as a percentage and whether it meets 0.95. Mark unavailable results unscored. Avoid adding filler, making speculative edits, or repeatedly scoring versions to reach the threshold.
9. Return each paste-ready answer first, labeled with the path that ran ("Emulate /write", "local", or "local (under 50 words)"), followed by counts, the excerpts used, a one-line note per edit, and the score. Leave submission to Kyra.

## Editing Emulate text

Full sentences written by Claude pull the Pangram score down, so edit Emulate's text surgically:

- Change the smallest span that fixes the problem: delete an unsupported word or clause, or swap a few words for a short replacement. Leave every other word as Emulate wrote it.
- Take replacement words from Kyra's own excerpts when they fit; otherwise use the fewest plain words that make the fact or point accurate.
- Never write or rewrite a full sentence or phrase-length passage in Claude. If a fix truly needs a new sentence, send a revised prompt back through Emulate instead, then repeat the fact check.
- Keep the prose grammatical; do not scatter word insertions to break up phrasing.
- A false or unsupported fact is always removed, even if it means a deletion. A weak but accurate sentence stays unless the interviewer read finds it confusing.
- Report each edit in one line: what was removed or swapped, and why.

## Local drafting

Used for fields under 50 words, or when Emulate is unavailable. Reuse Kyra's own relevant wording, keeping connected sentences together when they explain what she did, the result, and why it mattered. Let the prompt and its actual limit determine length; trim detours and dated details. Write only the missing transitions in Claude, then continue from step 6.
