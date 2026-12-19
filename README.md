# Medical Knowledge Drift (MKD)

**Author:** Ziyad Wahabi

Medical Knowledge Drift is a Python tool for auditing citations on medical Wikipedia pages. It retrieves cited sources, checks whether the retrieved text supports the Wikipedia statement, and can optionally search for newer evidence.

This repository is a **software tool for running your own audits**. The author's study results are kept apart in [results/](results/) and are not needed to run the tool. Choose the Wikipedia pages you want to examine; the outputs from your run are created on your own computer.

> The tool's AI verdicts are automated assessments of retrieved text. They are not human judgments, do not establish clinical truth, and should not be used as medical advice.

## Study results

The results of the author's study are in [results/](results/), separate from the tool. See [results/README.md](results/README.md) for how to read them.

## 1. Download and open the project

1. On this GitHub page, click **Code → Download ZIP**.
2. Extract the ZIP somewhere on your computer.
3. Open Visual Studio Code.
4. Select **File → Open Folder** and choose the extracted `Medical-Knowledge-Drift` folder. You should see `citation_auditor.py` in the Explorer panel.

You can also use Git:

```bash
git clone https://github.com/xairu23/Medical-Knowledge-Drift.git
cd Medical-Knowledge-Drift
code .
```

The clone command above points directly to this repository.

## 2. Install Python packages

Use Python 3.11 or newer. In VS Code, select **Terminal → New Terminal**.

**Windows PowerShell:**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
New-Item -ItemType Directory -Force local_runs
```

**macOS or Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
mkdir -p local_runs
```

The first run may download the local text-embedding model used by the semantic excerpt feature.

## 3. Add your own API key

1. In VS Code, open the `.env` file you just created.
2. Add the API key from your own provider account. For the examples below, use Gemini:

```dotenv
GEMINI_API_KEY=paste_your_own_key_here
```

3. Save `.env`.

You do not need to fill every setting in the file. Start with `GEMINI_API_KEY`. Also set `CONTACT_EMAIL` to your own email address: the tool sends it to the public literature APIs it queries, as their usage rules ask. Other provider settings are only needed when you select those providers or enable features that use them.

**Never share your `.env` file or upload it to GitHub.** The repository's `.gitignore` excludes it, but always check what you are about to commit.

## 4. Choose the Wikipedia page or pages YOU want to audit

The tool does not load the author's study page list. You provide your own page titles.

**One page, source retrieval only (no LLM claim check):**

```bash
python citation_auditor.py --page "YOUR WIKIPEDIA PAGE TITLE" --limit 3 --output local_runs/my_audit
```

**One page, with Gemini checking the cited text:**

```bash
python citation_auditor.py --page "YOUR WIKIPEDIA PAGE TITLE" --check-claims --provider gemini --limit 3 --output local_runs/my_audit
```

Replace `YOUR WIKIPEDIA PAGE TITLE` with a real page title, for example `Alzheimer's disease`. `--limit 3` means at most three references per page; it is useful for a small first run. It does not guarantee a fixed number of API calls.

**Several pages in one run:**

```bash
python citation_auditor.py --pages "PAGE TITLE ONE,PAGE TITLE TWO" --check-claims --provider gemini --limit 3 --output local_runs/my_pages_audit
```

**A page list you create yourself:**

Create `local_runs/my_pages.txt` with one Wikipedia page title per line, then run:

```bash
python citation_auditor.py --pages-file local_runs/my_pages.txt --check-claims --provider gemini --limit 3 --output local_runs/my_page_list_audit
```

You can also ask the tool to create a random sample from a Wikipedia category using your own category, sample size and seed. This creates a page-list file for your own study; it does not use the author's page list:

```bash
python citation_auditor.py --sample-pages "Category:Neurological disorders" 30 42 local_runs/my_sample.txt 30000
```

Then pass that file to the `--pages-file` command above.

## 5. Optional: check for newer evidence

Newer-evidence checking makes additional literature-search and model requests and can take substantially longer or use more API quota. Once your basic audit works, you can add `--check-drift`:

```bash
python citation_auditor.py --page "YOUR WIKIPEDIA PAGE TITLE" --check-claims --check-drift --provider gemini --limit 3 --output local_runs/my_drift_audit
```

Check your provider's current pricing, rate limits and terms before larger runs. The number of requests depends on the pages, citations, retrieval results and enabled features.

## 6. Open your results

The tool writes files using the output prefix you chose. For example, `--output local_runs/my_audit` creates files such as:

- `local_runs/my_audit.json` — detailed audit record.
- `local_runs/my_audit_citations.csv` — tabular citation results.

Create an HTML report from the JSON file with:

```bash
python report.py local_runs/my_audit.json
```

The report is saved next to the JSON file and opened in your browser.

All generated files should stay in `local_runs/`. That folder is excluded by `.gitignore`, so your own results are not accidentally added when you publish code changes. Do not upload result files unless you have deliberately reviewed them and decided to share them.

## Repository files

| File | What it is for |
|---|---|
| `citation_auditor.py` | Main audit program: page retrieval, citation/source processing, optional claim checks and newer-evidence checks. |
| `report.py` | Turns a JSON audit output into a browsable HTML report. |
| `requirements.txt` | Python packages used by the tool and its optional features. |
| `.env.example` | Blank settings template. Copy it to `.env` and add your own keys. |
| `.gitignore` | Helps keep API keys, caches and your local run outputs out of Git. |
| `LICENSE` | MIT license and author attribution. |
| `VERSIONS.md` | Short code-provenance note relevant to the research paper; it contains no study output data. |

## Important limitations

- Results depend on which pages you choose, the Wikipedia revision and the retrieved source text available when you run the tool.
- Automated checks can be wrong or incomplete. A result that a citation supports a sentence does not prove the sentence is clinically true.
- Some features depend on third-party APIs, which can change, rate-limit requests or charge for usage.
- The preserved code history used in the original study is described in [VERSIONS.md](VERSIONS.md). The study's results are in [results/](results/), separate from the tool.

## License

The software is released under the [MIT License](LICENSE). The license applies to this code, not to the external papers, websites or datasets users may retrieve. Respect the terms and copyright rules for any material you access or redistribute.
