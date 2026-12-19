# Study results

This folder holds the results of the author's study: 125 Wikipedia medicine pages. It is separate from the tool.
To run your own audit, use the [main README](../README.md). Nothing here is needed to run the code.

The labels are **automated AI verdicts** about whether the retrieved source text supports a Wikipedia sentence.
They are not medical advice, and they do not show that a Wikipedia statement is true or false.

## How to read it

1. Start with `summary/headline_numbers.csv` for the main counts.
2. `labels/pairs.csv` has one row per **sentence-source pair** (one Wikipedia sentence and one cited source). This is the paper's unit.
3. `labels/instances.csv` has one row per **citation instance**. The same pair can occur many times on a page.
4. Join files on `pair_id`.

CSV files are UTF-8. No Wikipedia sentences, abstracts, article text or quotes are included. To see a sentence, open the page at its `revision_id`.

### What the labels mean

| Label | Meaning |
|---|---|
| `SUPPORTS` | The retrieved text backs up the sentence. |
| `PARTIALLY_SUPPORTS` | It backs up part of the sentence. |
| `NOT_ADDRESSED` | Right topic, but the text does not say this. |
| `CONTRADICTS` | The text shown to the AI appears to conflict with the sentence. A flag to check, not proof. |
| `UNRELATED` | The retrieved text is about something else. |
| `SKIPPED`, `NOT_IN_ABSTRACT`, `NOT_IN_BOOK_SNIPPETS`, `DEAD_LINK` | Not graded: the source could not be read well enough, or at all. |
| `ERROR` | The check failed (for example, a provider limit). Not rerun. |
| `UNKNOWN` | No usable verdict (one instance). |

Only the first five are "graded".

## Files and columns

### `labels/instances.csv` (230,039 rows; backs sections 3.1, 3.3, 4.1-4.4)

| Column | Meaning |
|---|---|
| `page_title` | Wikipedia page. |
| `revision_id` | Revision of the page that was read. |
| `citation_number` | Number of the reference on the page, as assigned by the tool. |
| `instance` | 1 for the first use of that reference, 2 and up for later uses. |
| `pair_id` | Identifier of the sentence-source pair. It cannot be recomputed from this folder because the sentences are not included. |
| `source_id` | Identifiers written in the Wikipedia citation (`doi:`, `pmid:`, `pmc:`, `isbn:`, `url:`), separated by spaces. Empty if the citation had none (5,141 rows). Signed access parameters were removed from the end of a few URLs. |
| `model` | Model that gave the claim-check label. Empty if no model did. |
| `provider` | Provider route for that model. |
| `label` | Claim-check label (see above). |

### `labels/pairs.csv` (29,111 rows; backs table 4.2 and sections 4.1, 4.4)

| Column | Meaning |
|---|---|
| `pair_id`, `page_title` | As above. |
| `source_id` | Source identifiers seen across the instances; different sets are separated by `\|`. |
| `number_of_instances` | Rows in `instances.csv`. |
| `labels_across_instances` | Each label with its count, for example `SUPPORTS:3;SKIPPED:1`. |
| `pair_outcome` | The label if all instances agree, otherwise `MIXED`. Table 4.2 counts pairs whose outcome is one of the five graded labels. |
| `models` | Models that graded any instance. |

### `pages/` (backs section 3.1)

- `pages.csv`: `page_title`, `revision_id`, `permanent_link`, `citation_instances`, `pairs` (125 rows).
- `source.txt`: the Wikipedia category, how the pages were picked (seed, filter, date) and the code that did it.

### `hand_checks/` (backs section 4.3)

**`flagged_pairs.csv`** (337 rows): every pair labelled `CONTRADICTS` at least once. `pair_id`, `page_title`, `citation_number` (all instances, separated by `;`), `number_of_instances`, `number_of_CONTRADICTS_labels`, `models_used` (models on all instances of the pair, with counts). Of these, 249 had `CONTRADICTS` in every instance.

**`review_cards.csv`** (306 rows): the author's review of flagged pairs. It was **not blind** (the reviewer knew each pair had been flagged). The individual review records are published here, and their aggregate results are reported in the paper (Table 5).

| Column | Meaning |
|---|---|
| `card_number`, `part` | Card 1-58 is part 1, card 59-306 is part 2. |
| `pair_id` | The pair shown on the card. |
| `my_answer` | The author's answer. Empty if blank or not found (see "Known gaps"). |
| `answer_scale` | `3` for part 1: `CLASH`, `NO_CLASH`, `UNSURE`. `6` for part 2: `SUPPORTS` (yes), `PARTIALLY_SUPPORTS` (part), `CONTRADICTS` (opposite), `NOT_ADDRESSED` (silent), `UNRELATED` (wrong document), `CANT_JUDGE` (can't tell). Do not merge the two scales. |
| `comment` | The author's note, as typed. |
| `pair_on_more_than_one_card` | Whether the same `pair_id` is on another card (none is). |
| `card_id` | The card's label in the review tool. |
| `answer_source` | Where the saved answer came from. |

**`blind_check.csv`** (240 rows): the earlier 240-card deck, in which the model's verdict was hidden. 89 cards were answered.
Columns: `pair_id`, `my_answer`, `in_flagged_pairs`, `in_review_cards`, `review_card_numbers`, `blind_id`, `model_stratum` (the model's label, hidden during the check), `comment`, `answer_origin` (see the note on the initial check under `summary/`).

The options the blind-check tool showed, quoted from its code:

```js
const LABELS=[["SUPPORTS","Excerpt clearly confirms the sentence"],["PARTIALLY_SUPPORTS","Confirms part, not all (a detail is missing or narrower)"],["CONTRADICTS","Excerpt says something different or opposite"],["NOT_ADDRESSED","Right topic, but does not say this"],["UNRELATED","Excerpt is about something else"]];
const NM=[["YES","The source says this"],["PART","Says some of it, not all"],["OPPOSITE","The source says the contrary"],["SILENT","Right topic, but does not say it"],["WRONG DOC","About something else"]];
<button class="skip" id="skip">6 · CAN'T TELL</button>   // stored as CANT_JUDGE
```

**`reconciliation.txt`**: how the flagged pairs, the review cards and the blind check overlap, and the part 2 `CONTRADICTS` count per card and per pair.

### `summary/`

| File | Backs | Where the numbers come from |
|---|---|---|
| `headline_numbers.csv` | Sections 3.1, 3.3, 4.1, 4.3, 4.4 | Computed from the files in `labels/`. |
| `table_4.2_verdict_shares.csv` | Table in 4.2 | Copied from the paper; the counts match `labels/pairs.csv`. |
| `table_4.5_sensitivity.csv` | Table in 4.5 | Copied from the paper. Not recomputable from this folder (needs quotation checks). |
| `table_4.6_newer_evidence.csv` | Table in 4.6 | Copied from the paper. Not recomputable from this folder (newer-evidence labels per pair are not included). |
| `model_share_of_graded_instances.csv` | Appendix on model use | Computed from `labels/instances.csv`. |
| `initial_contradiction_check.csv` | Initial human review, 4.3 | The 28 contradiction cards answered in `blind_check.csv`. See the note below. |
| `public_benchmark_as_reported.csv` | Section 4.4 | Copied from the paper's text. The per-question benchmark files are not included. |

**Note on the initial check.** Of the 28 contradiction cards answered, the reviewer judged 11 direct conflicts, 15 not direct conflicts and 2 unjudgeable. For the 15, the finer label (8 `SUPPORTS`, 5 `NOT_ADDRESSED`, 2 `PARTIALLY_SUPPORTS`) may have been assigned by an AI assistant, as the paper states; the saved files do not record who chose each one. Read those 15 as "not a direct conflict", not as confirmed human five-way labels.

### `models.md`

Model IDs with their providers, and the prompt templates.

## Known gaps

- **Part 1 answers:** 27 of the 58 are not in the saved files (cards 13-16, 19-26, 28, 30, 32-34, 37-40, 44, 47-50, 53), so they are left empty. All 58 were answered; the recorded totals were 33 `NO_CLASH`, 21 `UNSURE` and 4 `CLASH`. Only 6 of the 8 comments were found.
- **Blind-check row T197:** its pair cannot be established (three candidates). It was not answered.
- **Pages 1-26:** the code used for them was not preserved (see [VERSIONS.md](../VERSIONS.md)).
- **Sampling:** the category member list and page sizes on the sampling date were not saved.
- **Newer-evidence check:** the model behind each result is not recorded in the result tables.
- **Earlier 30-pair and 200-pair sets:** their files hold no answers, so they are not included.
- **Batching defect:** some verdicts may be attached to the wrong source (paper section 4.5). `UNRELATED` is the most affected.
