# Dental AI Skills

**Structured AI protocols for dentists, researchers, and dental educators.**

Structured appraisal workflows for Claude, Codex and ChatGPT, with worked examples and explicit evidence limits. Outputs still require clinical review.

**Start here:** [Journal Club Starter Kit](examples/journal-club-starter-kit.md) · [Paper Numbers Check](examples/paper-numbers-check.md) · [Author relationship review](dental-author-disclosures/)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

---

## What's Inside

| Skill | Who It's For | What It Does |
|-------|-------------|--------------|
| [**Dental Author Disclosures**](dental-author-disclosures/) | Researchers & journal clubs | Dated, sourced author relationship register; distinguishes disclosures, external evidence and uncertainty without inferring bias |
| [**Research Critic**](research-critic/) | Researchers & PhD students | Single-paper appraisal: PICO extraction → bias tool selection (RoB 2 incl. cluster and crossover variants; split-mouth via crossover logic plus paired-design checks; ROBINS-I, QUADAS-3, AMSTAR 2, Newcastle-Ottawa, JBI, ARRIVE+SYRCLE, CRIS) → dental red flags → claim-to-evidence map → Study Credibility score |
| [**Clinical Evidence Reviewer**](clinical-evidence-reviewer/) | Clinicians | Body-of-evidence reviews: runtime-aware retrieval mode, PICO, GRADE certainty **per critical outcome**, guideline-vs-consensus distinction, patient selection, "what's unknown" |
| [**Dental Evidence Retriever**](dental-evidence-retriever/) | Researchers, clinicians | Literature search workflow: PICO → PubMed/Cochrane/guideline-body/ClinicalTrials.gov/PROSPERO strategies → retrieval log. Honest about runtime — no fabricated citations |
| [**Dental Paper Fetch**](dental-paper-fetch/) | Researchers, clinicians, journal clubs | Gets the free full-text PDF and the figures of a paper by PMID, DOI, PMCID or title, from legal open-access sources only (PubMed Central, OpenAlex, Europe PMC, CORE, OpenAIRE, Semantic Scholar). Keeps one paper library on disk, checks it before any download, and imports existing PDF folders into it. Reports a paywalled paper with its link. No way around paywalls or bot checks |
| [**Dental Statistical Forensics**](dental-statistical-forensics/) | Researchers, reviewers | Deep numerical audit: SD/range, CIs, effect sizes, MCID, individual predictability, unit-of-analysis errors, clustering, multiplicity, missing data, model appropriateness, measurement reliability, and claim-to-number discipline |
| [**Dental Evidence Report Artifact**](dental-evidence-report-artifact/) | Educators, researchers | Turns completed critiques, evidence reviews, retrieval logs, and statistical audits into polished HTML/PDF-ready reports without adding new evidence claims |
| [**Dental Content Creator**](dental-content-creator/) | Educators & marketers | Audience-aware content with platform adaptations (LinkedIn/X/Instagram), no-overclaim guardrails, evidence-backed mode |
| [**Dental Image Generator**](dental-image-generator/) | Anyone creating visuals | AI clinical illustrations via OpenAI's Images API (paid, `gpt-image-2.5-sunburst` by default): surgical diagrams, patient infographics, branded content |

**Scientific-literature workflow.** The scientific workflow skills are designed to work together:

```
PMID, DOI or title → Get the full text: dental-paper-fetch → PDF and figures for the skills below
                      (free legal copies only; a paywalled paper is reported with its link)

Question → dental-evidence-retriever  →  body of evidence → clinical-evidence-reviewer
            (search strategy + log)                          (GRADE per outcome, guidelines, recommendations)
                                      ↘ numerical disputes → dental-statistical-forensics
                                        (effect size, SD/range, CI, MCID, model validity)

Single paper to appraise → research-critic → dental-statistical-forensics
                            (single-paper credibility)         (numbers and predictability audit)

Completed analysis → dental-evidence-report-artifact
                     (HTML/PDF-ready report, teaching handout, journal-club artifact)
```

`research-critic`, `clinical-evidence-reviewer`, `dental-evidence-retriever`, `dental-statistical-forensics`, and `dental-evidence-report-artifact` hand off to each other automatically when a question belongs in another layer of the workflow.

`research-critic`, `clinical-evidence-reviewer`, `dental-evidence-retriever`, `dental-statistical-forensics` and `dental-author-disclosures` read the full text, not the abstract. When the runtime can run scripts, they get the PDF with `dental-paper-fetch` first. Otherwise they ask for a PDF you may lawfully share. Their output states whether the full text, part of it or only the abstract was read.

![Iasella statistical forensics report preview](examples/assets/iasella-forensics-preview.svg)

---

## Installation

The skills work in **Claude Code**, the **Claude apps** (desktop and claude.ai), **Codex** and **ChatGPT**. Other tools that read `SKILL.md` folders, or that accept a text file, work too.

All nine skills are text protocols. Two of them also run a Python script on your computer, so they need Claude Code or Codex: `dental-paper-fetch` (Python 3.10 or newer and internet access) and `dental-image-generator` (the same, plus your own paid OpenAI API key). The helper scripts of the other skills are optional.

| Tool | Fastest route |
|---|---|
| Claude Code | `gh skill install`, or copy the folders to `~/.claude/skills/` |
| Codex | Copy the folders to `~/.agents/skills/`, or `gh skill install` for one project |
| Claude desktop app, claude.ai | Add the `SKILL.md` files to a Project |
| ChatGPT | Attach the `SKILL.md` file to a chat or a Project |

### Claude Code (Terminal)

One command, with [GitHub CLI](https://cli.github.com/) 2.90 or newer:

```bash
gh skill install Tuminha/dental-ai-skills --all --agent claude-code --scope user
```

It copies the nine skill folders, with their scripts and reference files, to `~/.claude/skills/`. With `--scope project` inside a repository it installs for that project only. GitHub calls `gh skill` a [preview](https://github.blog/changelog/2026-04-16-manage-agent-skills-with-github-cli/), so its options may change. Checked on 2026-12-10 with GitHub CLI 2.96.0.

Or copy the folders yourself. Keep a copy of any installation you have customised before you replace it:

```bash
git clone https://github.com/Tuminha/dental-ai-skills.git
cd dental-ai-skills
mkdir -p ~/.claude/skills
cp -r research-critic clinical-evidence-reviewer dental-evidence-retriever \
      dental-statistical-forensics dental-evidence-report-artifact \
      dental-author-disclosures dental-paper-fetch \
      dental-content-creator dental-image-generator ~/.claude/skills/
```

| Scope | Path | Applies to |
|---|---|---|
| **Personal** | `~/.claude/skills/<skill-name>/SKILL.md` | All your projects |
| **Project** | `<project>/.claude/skills/<skill-name>/SKILL.md` | One project only |

For the scientific-literature workflow, the first seven folders of the copy command are enough.

Claude Code reads the YAML frontmatter and loads a skill when its description matches your prompt. You can also call any skill by name: `/research-critic`, `/clinical-evidence-reviewer`, `/dental-evidence-retriever`, `/dental-statistical-forensics`, `/dental-evidence-report-artifact`, `/dental-author-disclosures`, `/dental-paper-fetch`, `/dental-content-creator`, `/dental-image-generator`.

### Codex (Desktop or CLI)

Clone this repository, then copy the **whole folder** for each skill you want into
`~/.agents/skills/` (personal scope) or `<project>/.agents/skills/` (project scope).
Preserve any customised installation before replacing it. For a first skill:

```bash
git clone https://github.com/Tuminha/dental-ai-skills.git
mkdir -p ~/.agents/skills
cp -R dental-ai-skills/research-critic ~/.agents/skills/
```

Start a new Codex session and invoke `$research-critic`. Add *"Use the headings and labels of its Output Format"*
to the request (the ChatGPT steps below say why). Use the same folder-copy
pattern for `dental-author-disclosures` and the other skills. No API key is needed
for the instructions or offline number checks; browsing and image generation depend
on your host's tools. [Official Codex installation guidance](https://learn.chatgpt.com/docs/build-skills).

For one project, GitHub CLI can do the copy. Inside the repository, this command puts the nine folders in `.agents/skills/` (checked on 2026-12-10 with GitHub CLI 2.96.0):

```bash
gh skill install Tuminha/dental-ai-skills --all --agent codex --scope project
```

### Claude desktop app or claude.ai

1. **Download:** click the green "Code" button above, then "Download ZIP". Unzip the folder anywhere on your computer.
2. Open **Projects** and create a project, for example "Dental AI Skills".
3. Add the `SKILL.md` files of the skills you want to the project knowledge. For `dental-statistical-forensics` and `research-critic`, also add the files in their `references/` folders. Every skill file has the same name, so rename each copy after its skill first (for example `research-critic.md`): that keeps them apart in the list.
4. Chat inside that project.

> **Tip:** If Claude doesn't follow the protocol, start your prompt with: *"Following the Research Critic protocol, critique this study..."*

Claude also has its own skill upload (Customize, then Skills). It is not tested with these files. Eight of the nine skills carry two frontmatter fields that only Claude Code reads, `when_to_use` and `effort`, and Anthropic's documentation says the upload stops with an error on a field it does not know ([Claude Code docs](https://code.claude.com/docs/en/skills), section "Using skill frontmatter outside Claude Code", read on 2026-12-10).

### ChatGPT

1. Open a new chat, or create a Project.
2. Attach the `SKILL.md` file of the skill you want. For `dental-statistical-forensics` and `research-critic`, attach the files in their `references/` folders too.
3. Ask ChatGPT to follow the attached protocol. One skill at a time works best.
4. For `research-critic`, add: *"Use the headings and labels of its Output Format."* In our tests of December 2026 (through the API), GPT-6.3 Astra did not use those headings and labels in any of 16 reviews without this sentence. In the one review with it, it used all of them.

Do not paste a skill into **Custom Instructions**. OpenAI's help page gives that field 1,500 characters on the Free and Go plans and 5,000 on paid plans ([Custom instructions in ChatGPT](https://help.openai.com/en/articles/8096356-custom-instructions-in-chatgpt), read on 2026-12-10). All nine skill files are longer than 5,000 characters.

ChatGPT also has a skill upload (Plugins, then Plugin Directory, then Skills, then Add). OpenAI's help page lists it for Business, Enterprise, Edu and Healthcare plans ([Skills in ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt), read on 2026-12-10). It is not tested with these files.

### Other AI tools

The skills are plain Markdown. For a tool that reads skill folders (Cursor, GitHub Copilot, Gemini CLI and others), `gh skill install` has an `--agent` value: run `gh skill install --help` for the list. In any other tool, attach or paste `SKILL.md`, plus the skill's `references/` files where it has them.

For skills with supporting resources, copy or upload the **full skill folder**, not only `SKILL.md`, whenever the platform allows it. This matters especially for `dental-statistical-forensics`, which depends on `dental-statistical-forensics/references/`, and for `dental-evidence-report-artifact`, which uses its `assets/` template and renderer script. If a platform only accepts one text prompt, paste `SKILL.md` plus the relevant reference files listed in the skill's "Reference Loading" or helper sections.

### Portability note: how the YAML frontmatter behaves across surfaces

| Surface | Frontmatter fields read | Network access | Notes |
|---|---|---|---|
| **Claude Code** | `name`, `description`, `when_to_use`, `effort`, `allowed-tools`, etc. (full Skills spec) | Full (via your machine) | Auto-discovery uses `description` + `when_to_use` to match prompts. `clinical-evidence-reviewer` and `dental-evidence-retriever` can perform real retrieval here. |
| **claude.ai (Projects)** | Skill body is read; frontmatter is generally ignored or absorbed as context | Browsing varies by plan | Skills still work because the body is self-sufficient. Retrieval may or may not be possible — the retrieval-mode block handles this. |
| **Claude API (Agent Skills)** | The fields of the open Agent Skills spec. Anthropic's documentation says an upload stops with an error on any other field, and eight of these skills carry `when_to_use` and `effort` (not tested here) | **No network by default** | Skills are pure instructions. `clinical-evidence-reviewer` will branch into "no live retrieval" mode and demand verified or labeled citations. |
| **ChatGPT (attached file)** | Frontmatter is read as plain text — only the body matters | Browsing if enabled | Same as above; the body is self-sufficient. |

The skills are designed so the *body* is the contract. YAML frontmatter improves Claude Code ergonomics but is not required for the skill to work elsewhere.

### Image generator setup (Python and an OpenAI API key)

```bash
cd dental-image-generator
export OPENAI_API_KEY="your-key-from-platform.openai.com/api-keys"
python3 scripts/generate_dental_image.py --prompt "Your description" --style clinical --output image.png
```

The script uses only the Python standard library (Python 3.10 or newer), so there is nothing to install. The API is paid: OpenAI bills each image by output tokens. `--dry-run` prints the request without calling the API, and `--help` works without a key. An output file that exists is not replaced unless you add `--overwrite`; the run stops before any request is sent. A file that appears while the request runs is left as it is, and the image is saved beside it as `name-1.png`.

---

## Skills in Detail

### Research Critic

The peer reviewer you wish you had. Feed it a single paper and get:

- **Ten points first**: the default is a short report: up to ten problems, ordered by what they do to the paper's main conclusion, each with its page, the paper's own words or numbers, a check you can repeat, and the effect on the conclusion. Ask for the full report to get the tables, the bias tool item by item, the claim map and the score.
- **Mandatory Phase 0 extraction first** — PICO, study classification (including randomization structure), unit of analysis, design essentials checklist — before any critique.
- **Source text record**: Phase 0 table 0D states whether the full text, part of it or only the abstract was read, where it came from, its license, whether supplements were read, and the paper's retraction status with the source and date of the check. A retracted paper is named as such in the first line and is not treated as usable evidence.
- **Correct bias tool, in its native format**: auto-selects RoB 2 (incl. cluster and crossover variants; split-mouth via crossover logic plus paired-design checks), ROBINS-I, QUADAS-3 (preferred; QUADAS-2 only for legacy), AMSTAR 2 (using its native High/Moderate/Low/Critically Low confidence, not a fake score), Newcastle-Ottawa (star system), JBI, ARRIVE 2.0 + SYRCLE for animal, CRIS for in-vitro dental.
- **Unit-of-analysis audit** — patient / implant / tooth / site / surface levels, flags hierarchical-clustering mistakes.
- **Dental-specific red flags** — split-mouth clustering, success vs survival conflation, 2017 World Workshop definitions, short follow-up sold as long-term, implant-level vs patient-level mismatch, examiner calibration, radiographic standardization.
- **Integrity signals** — the source table records corrections, PubPeer comments, listings by automated screening tools (always "not confirmed") and whether raw data were published, without a score.
- **Figure check**: Phase 6B looks for a picture part shown twice as two different samples, groups or time points. `scripts/figure_overlap.py` (numpy, and pymupdf or pypdf with pillow) lists parts of the PDF's pictures that appear twice, also mirrored, turned by 90 or 180 degrees, or resized, and saves each pair side by side. A second pass compares blot strips (western blots and gels) with each other, also brighter or darker, mirrored, flipped top to bottom, turned 180 degrees or resized by up to 6 percent; `--no-blots` turns it off. The `--json` report keeps its earlier keys and adds `blot_check` ("on" or "off"), `blot_strips_checked` (strips that were compared with another one) and `blot_findings`: for each pair the two strips' pages, pictures and boxes, a difference (0 means the same picture; pairs at 0.1 or more are not listed), the size of the second strip next to the first, and the turn. It also counts the pictures it could not read, or only in part, or that came out as one plain grey, or that are of a kind the PDF reader may give wrongly (`unreadable_pictures`). When it knows of a picture that was left out, `coverage` is "partial", or "not_checked" when no picture was compared, and `small_picture_pages`, `unreadable_picture_pages` and `low_detail_picture_pages` (too faint, plain or thin for the search) name the PDF pages to check by eye. `pictures_checked` counts only pictures that were compared. `same_picture_object_on_two_pages` names the pages that draw one stored picture again; equal page numbers mean that it is drawn twice on that page. Pictures are compared as they are stored, with their masks applied: a part that the page cuts off, covers or turns is not seen that way. Without `coverage` it knows of none; drawn charts are never compared, and a damaged picture can come out wrong without a message. Each candidate is a place to look, and the reader decides after checking the legend. A "Figure check" line under the Quick Verdict says how the check was done and what it found. The script compares blot strips only whole or by a large part: a single lane or band repeated inside one strip, or one lane copied alone, is missed. It also misses a blot strip that touches text or lines, a strip stored as its own picture under 100 pixels high, a strip copy resized or stretched by more than 6 percent, a small repeated area, strong contrast changes and drawn figures. In doubt, `scripts/pixel_check.py` (numpy and pillow) compares two parts the reader picks, from picture files or from pictures stored in the PDF, and gives a mean grey difference, after lining them up (also turned or mirrored) and setting both to one contrast, with one word: same (up to 5), unsure (over 5 and under 7) or different (7 or more). `--out` saves the two parts and their difference one under the other; `--json` gives `first`, `first_box`, `second`, `second_box`, `difference`, `verdict`, `meaning`, `turn`, `second_resized`, `shift`, `compared` and `limits`. For a faint part (a spread under 15 grey levels) the word is always unsure, and on a single smooth band "same" is not a sign of a copy. "Different" never closes a case: on marked repeats of a public image set (BioFors) the check said "different" for 224 of 370 microscope pairs and 68 of 474 blot pairs. Such a pair stays open in the "Figure check" line unless the legend explains it, or the tissue or the bands themselves differ. The limits were set on 9 pairs from 4 papers and 6 made-up pairs; a first test on 30 pairs from 3 other papers did not confirm them (2 of 3 copies named in a retraction notice were faint and scored different), so a number is a reason to look, not proof. With `--crops` it also saves a very small picture to open first: where a tool gives pictures back as text, the review then opens no large one.
- **Statistical Forensics Triage** — forces SD/range, CI, MCID, individual-predictability, multiplicity, missing-data, and model-appropriateness checks before the paper's numerical claims are accepted.
- **Claim-to-evidence mapping** — checks every Discussion claim against the actual results.
- **Study Credibility score** (renamed from "Overall Evidence Quality"): 0–3 for each of five domains (Design, Methods, Statistics, Bias, Citations), total /15. Funding and relationships are reported, not scored. High credibility ≠ "strong evidence for clinical use"; that's a body-of-evidence question and hands off to `clinical-evidence-reviewer`.
- **Actionable output in the full report** — fatal flaws (up to 5, not forced), fixable issues, what would be needed to trust the study.

### Clinical Evidence Reviewer

Evidence-graded decision support, body-of-evidence and outcome-centric:

- **Evidence Retrieval Mode block** — declares runtime (Claude Code / claude.ai / API / unknown), whether live search is possible, what sources were searched. Prevents hallucinated citations in no-network runtimes.
- **Full text line**: the retrieval block states whether the full text of the key studies was obtained, and from which source.
- **PICO before synthesis** — pins population, intervention, comparator, outcomes, setting, time horizon.
- **GRADE certainty per critical outcome** — survival, marginal bone level change, biological complications, aesthetics (PES/WES), patient-reported, retreatment, adverse events. Not a single global rating.
- **Guideline-vs-consensus distinction** — evidence-based guidelines (EFP S3, ADA EBD) are reported with methodology + strength + certainty as stated by the guideline. Pure expert consensus stays at Level V.
- **Strict citation policy** — every clinical claim cites DOI/PMID/guideline document or carries an explicit uncertainty label. A retracted paper is never cited as support, and the review says when retraction status was not checked.
- **Currency check** — ✅ Current / ⚠️ Aging / 🔴 Outdated. Older sources are not automatically outdated.
- **Patient selection, failure modes, what's unknown.**
- **Hand-off to `research-critic`** when the user asks a single-paper question, and to `dental-evidence-retriever` when the literature has not been searched yet.

### Dental Evidence Retriever

Literature-search workflow for dental clinical questions:

- **Runtime-honest** — declares whether live retrieval is possible and never fabricates results.
- **PICO → search strategy** for PubMed (MeSH + free-text), Cochrane CENTRAL, EFP/AAP/EAO/ITI/ADA/NICE/AAOMS guideline repositories, ClinicalTrials.gov, PROSPERO.
- **Retrieval log** — reproducible Boolean queries, date, result counts, per-source status — that `clinical-evidence-reviewer` can consume directly.
- **Full text line**: the Retrieval Mode block states whether the full text of the papers handed off was obtained, and from which source.
- **Citation validation helper** — `citation_validator.py` checks the form of DOIs, PMIDs and PMCIDs by default; a well-formed identifier is **not** a verified citation. With `--check-network` it asks PubMed, PMC and Crossref for each record, prints title, first author, journal and year so you can compare them with the citation, marks papers listed as retracted or under an expression of concern, and ends with an error code when an identifier is unknown, retracted or could not be checked.
- **Hand-off** to `clinical-evidence-reviewer` (for grading), `research-critic` (for single-paper appraisal), and `dental-statistical-forensics` (for numerical audit).

### Dental Paper Fetch

Gets the paper, so the appraisal reads the full text:

- **Input**: a PMID, DOI, PMCID or title. `search` lists PubMed results, with citation counts from OpenAlex.
- **Legal open-access sources only**: the PubMed Central open-access bucket, OpenAlex locations, Europe PMC, CORE (with your own key), OpenAIRE and Semantic Scholar. No Sci-Hub or similar sites. No way around a paywall, CAPTCHA or bot check.
- **Clear result lines**: `SAVED`, `EXISTS`, `OPEN_MANUALLY`, `NO_FREE_COPY`, `NOT_FOUND`, then one count line per run with the saves per source. Exit code 2 means at least one paper was not saved, which is normal.
- **Retraction lines**: a paper that PubMed marks as retracted, or links to an expression of concern, gets a `RETRACTED` or `CONCERN` line before its result line. The index column `notice` holds the mark found on the day the file was saved and is not refreshed later, so an empty cell is not proof: run `get` again to read the current mark.
- **Measured coverage**: between 30 and 48 of every 100 periodontology and implant papers download automatically, in two samples of 100 and 40 papers; a fresh 100-paper run is still to do. Most of the rest are paywalled. The skill lists what to do then: your own library access, author-posted copies, a request to the authors that you write and send.
- **Patient files**: never point `import` at a folder that can hold patient files. A file name can be the name of a patient, so the tool sends no file name on its own. With `--search-names`, for a folder that holds only papers, the title in a file name is sent to PubMed and Crossref when neither a tag nor a DOI inside finds the paper.
- **Figures**: each figure is saved with its caption and the paper's license. `reuse_hint` says whether an image model may use a figure as a reference.
- **Script**: `scripts/paper_fetch.py`, Python 3.10 or newer, standard library only. Files go to `PAPERS_DIR`, default `./papers`, one PDF per paper named `<year> <first author> - <title> - <journal> [PMID n].pdf`, with an index that carries each file's sha256. `import` takes whole folders of existing PDFs and skips what is already there; `library stats` shows what the library holds. A `PAPERS_DIR` on an external drive is used only when the drive is connected.

### Dental Statistical Forensics

The numbers reviewer. Use it when the mean looks good but the SD, CI, MCID, missing data, clustering, or model choice may change the interpretation:

- **Core numerical audit** — outcome type, unit of analysis, effect estimate, precision, dispersion, clinical threshold, individual predictability, sample size, missing data, multiplicity, model appropriateness, claim discipline.
- **Dispersion and predictability lens** — explicitly asks whether SD / IQR / range undermine claims like "predictable," "clinically reliable," or "maintains esthetics."
- **Clinical threshold discipline** — compares effect size against MCID, failure thresholds, and measurement error instead of accepting p-values alone.
- **Dental hierarchy checks** — patient / implant / tooth / site / surface / sinus / scan / histologic-field clustering.
- **Domain modules** — ridge preservation and esthetic zone, sinus lift, periodontal treatment, implant outcomes, diagnostic accuracy, digital dentistry, and meta-analysis.
- **Claim-to-number discipline** — separates average treatment effects from individual-patient reliability and flags overinterpretation.
- **Deterministic helper** — `scripts/stats_forensics_calculator.py` computes, without third-party packages: Welch's t interval for a mean difference (wider than 1.96 standard errors in small groups), a 95% prediction interval for one new patient (both are normal-theory approximations, rough with small groups and skewed data), Newcombe's hybrid score interval for a risk difference (usable with zero events), SD/effect ratios, binary effect measures, and diagnostic likelihood ratios. It treats the two groups as independent and refuses impossible inputs such as a negative SD.
- **Consistency checks** — the same script finds numbers that cannot all be true: a mean or percentage that no set of whole numbers gives (GRIM, GRIMMER), an SD larger than the scale allows, Dice and IoU that do not fit together, and a p value that its own two-sided test cannot give (as statcheck does; a one-tailed test or an adjusted p can explain it). It also finds patterns that chance rarely gives, which honest data can show too: a baseline table more alike than randomisation usually gives (Carlisle's method, with Bolland's rounding limit), and repeated rows or rescaled columns in a data file. Each result is a flag, not a finding, and the report never states intent.

### Dental Evidence Report Artifact

Turns completed analysis into polished HTML/PDF-ready reports:

- **Separation of analysis and presentation** — formats completed outputs from `research-critic`, `clinical-evidence-reviewer`, `dental-evidence-retriever`, or `dental-statistical-forensics`; it does not invent evidence.
- **Standalone HTML template**: restrained clinical styling, metric cards, severity flags, sections, optional per-section tables (used for the author relationship register), and source tables.
- **Renderer script** — `scripts/render_evidence_report.py` converts compact JSON into an HTML report. Text fields take four marks (`**bold**`, `*emphasis*`, `` `code` ``, `[text](https://...)`); everything else is escaped. In the sources table, a citation's optional `url`, `PMID 12345678`, `doi:10.xxxx/...` and `doi.org` addresses become links. A link is built from the identifier as given and is not proof that the record exists.
- **Example artifact** — see [`examples/iasella-statistical-forensics-report.html`](examples/iasella-statistical-forensics-report.html) and the source JSON in [`examples/iasella-statistical-forensics-report-data.json`](examples/iasella-statistical-forensics-report-data.json).

### Dental Content Creator

Content that sounds professional, not AI-generated:

- **Audience modes** — adjusts tone, depth, and jargon for GPs, specialists, students, patients, or industry
- **Evidence-backed mode** — clinical claims cite sources (default for professional audiences); a citation counts as checked when its record was read in the session, and a claim counts as checked against a source only when its abstract or full text was read (a record without them is marked `findings not read`); when no retrieval is possible the output says so, a citation from memory carries `[Recalled citation — verify before use]` and no DOI or PMID, and an identifier given without its source is marked `metadata not verified` and is not named as the source of the content
- **Full content bundle** — main piece + LinkedIn + X/Twitter + Instagram + 5 hooks + CTA variants
- **No-overclaim guardrails** — no absolute outcome claims, no unsourced brand comparisons, case-selection caveats required
- **Advertising guardrail**: for a clinical service the skill asks where the content will run; when the local rules are not known it leaves out testimonials, time-limited offers and outcome promises, and says that the content was not checked against local advertising rules

### Dental Image Generator

AI-generated clinical visuals:

- **Three style presets** — clinical (textbook), patient-friendly (calming), infographic (modern)
- **Brand reference**: send your clinic's logo or brochure as an input image and the model matches its colours and style
- **Prompt cookbook** — tested prompts for surgical diagrams, patient handouts, social media graphics
- **What it does not make**: an image that could pass as a real patient, a clinical photo or a radiograph, a before-and-after or expected-result picture, or an edit of a real patient image. The skill asks for a check of every label and for a visible "AI-generated illustration" note
- **OpenAI Images API** (`gpt-image-2.5-sunburst` by default): paid per image, standard-library script, no design skills needed

---

## Troubleshooting

**"The AI isn't following the skill protocol."**
Start your prompt with the skill name: *"Using the Research Critic protocol, analyze..."* If that doesn't help, check that the SKILL.md is loaded in your project (not just mentioned in the chat).

**"Output looks generic, not specialized."**
Make sure you're working inside the project/conversation where the skill is loaded. In Claude Desktop, conversations outside the project don't have access to project knowledge files.

**"It's citing studies that don't exist."**
AI models can hallucinate citations. The Clinical Evidence Reviewer requires an Evidence Retrieval Mode block at the top of every response so you can immediately tell whether the citations come from a live search or from recalled memory. If retrieval was not possible, the skill must label recalled DOIs/PMIDs as `[Recalled citation — verify before use]`. Always verify DOIs before clinical or publication use. Ask: *"Verify this citation — is it real?"*

**"Can I use more than one skill at once?"**
Yes. Add multiple SKILL.md files to the same project. The AI will use whichever is relevant to your prompt. For best results with multiple skills, name the one you want in your prompt.

**"How do I check that Claude Code can parse the skills?"**
Run the included validator from the repo root:

```bash
python3 scripts/validate_skills.py
```

It checks every `*/SKILL.md` for YAML frontmatter and required metadata.

For the full repo smoke test, including `agents/openai.yaml`, examples, fixtures, and helper scripts:

```bash
python3 scripts/smoke_test_repo.py
```

The tests of the figure check need numpy, and pymupdf or pypdf with pillow (`python3 -m pip install numpy pymupdf pypdf pillow`). Without them those tests print SKIP with the reason.

---

## Testing

See [TESTING.md](TESTING.md) for manual test prompts and structural checks for each skill. The `fixtures/` folder includes compact regression fixtures for high-SD / individual-predictability, split-mouth clustering, QUADAS-3 diagnostic accuracy, AMSTAR 2 native judgment, implant survival-vs-success, and periodontal site-level clustering.

---

## About

Created by **[Francisco Teixeira Barbosa](https://periospot.com)** — periodontist, dental tech enthusiast, and founder of [Periospot](https://periospot.com).

These skills are opinionated by design. They enforce structured extraction before judgment, require citations or uncertainty labels, and include dental-specific checks that generic AI prompts miss.

**Newsletter:** [The Periospot Brew](https://periospot.com) — weekly AI + dentistry insights.

## License

MIT — use these however you want. If they help your research or practice, a star is appreciated.

---

*Built by [Periospot](https://periospot.com)*
