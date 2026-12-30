# Measuring retrieval and execution

The [retrieval report](spider-retrieval.json) asks whether the model would see every table used in a reference query. The [execution sample](spider-execution.json) checks whether generated SQL actually returns the reference rows. These answer different questions.

## Schema selection on Spider

The test covers all 1,034 public [Spider validation questions](https://huggingface.co/datasets/xlangai/spider) across 20 databases. Only physical table and column names, foreign keys and the question are used to retrieve tables. The scorer separately parses reference SQL with SQLGlot, including nested queries. It counts a match when the retrieved set contains all required tables. Extra tables affect the mean context size. Alternative correct joins may use different tables.

| Strategy | Complete coverage | Mean tables | Multi-table cases |
| --- | ---: | ---: | ---: |
| All tables | 1,034 / 1,034 | 4.52 | 459 / 459 |
| Existing keyword search | 987 / 1,034 | 2.76 | 414 / 459 |
| Existing keyword + graph | 995 / 1,034 | 2.93 | 420 / 459 |
| Keyword, fixed top 3 | 1,002 / 1,034 | 2.93 | 429 / 459 |
| Semantic, fixed top 3 | 1,000 / 1,034 | 2.93 | 426 / 459 |
| Hybrid, fixed top 3 | 1,007 / 1,034 | 2.93 | 433 / 459 |
| Hybrid + graph | 1,014 / 1,034 | 3.11 | 439 / 459 |

At equal initial budgets, hybrid retrieval covered five more questions than keyword search. Graph traversal recovered another seven while adding 0.18 tables per question on average. Schemas with three or fewer tables are always shown in full. The old keyword modes take up to three positive matches and fall back to the entire catalog when there are none. The full-schema baseline has perfect table coverage by construction.

## SQL execution on two local models

We ran both Qwen2.5-Coder-Instruct models on CPU with Q4_K_M quantization. Both runs used the same 40 validation questions, the same tables from hybrid retrieval with graph traversal and the same scoring rules. The sample contains two eligible validation questions per database, using seed 42, sorted database IDs and shuffled validation rows within each database. Eligible references run under the app's SQLite restrictions and return 1–100 rows. The scorer compares rows as multisets, including duplicates, unless the reference has a top-level ORDER BY. It then requires the same order. Column position matters and column labels are ignored.

| Model | First attempt | After correction | Calls | Median seconds per question | Final execution errors | Wrong rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [0.5B](spider-execution.json) | 21 / 40 | 21 / 40 | 52 | 2.58 | 11 | 8 |
| [1.5B](spider-execution-1.5b.json) | 23 / 40 | 23 / 40 | 48 | 5.15 | 8 | 9 |

Both models matched 18 questions. The larger model got five more right and missed three that the smaller model solved. Its median model time per question roughly doubled, including correction calls. The correction step retried eligible execution errors once and recovered zero matches across 20 retries. Neither model retried a query that ran successfully but returned the wrong rows.

This is a small, filtered diagnostic sample. The two additional matches do not establish that the larger model generalizes better. These figures are separate from official Spider scoring.

On the synthetic network challenge, [0.5B](qwen-challenge.json) and [1.5B](qwen-challenge-1.5b.json) used the same prompt hashes and database snapshot. Both scored 1/9. The application supplied the correct clarification about a missing date. Both models missed all six requests for rows and both requests for unavailable metrics. Keep human review enabled.

## Network prompt revision

This run compares the original network prompt at `09b6400` with the revised one on the same questions, databases and model files. It used the general Qwen2.5-Instruct 3B and 7B models, so these scores are not comparable with the Coder results above. Prompt changes were chosen using only the development suites (`examples`, `challenge_cases` and the new `development_cases`). The prompt was then frozen and run once on the other three.

| Questions | Model | Original | Revised, first attempt | Revised, one correction |
| --- | --- | ---: | ---: | ---: |
| Held out (63) | 3B | 30 | 39 | 47 |
| Held out (63) | 7B | 45 | 48 | 51 |
| Development (35) | 3B | 19 | 20 | 26 |
| Development (35) | 7B | 27 | 28 | 30 |

The original evaluator had no correction step, so compare first attempts to judge the prompt alone. The corrected column allows one extra request after a column or table error.

| Held-out suite | 3B original | 3B first / corrected | 7B original | 7B first / corrected |
| --- | ---: | ---: | ---: | ---: |
| Round two (18) | 10 | 10 / 14 | 14 | 17 / 17 |
| Orion (20) | 12 | 16 / 18 | 14 | 18 / 18 |
| Operations (25) | 8 | 13 / 15 | 17 | 13 / 16 |

**One result got worse.** On the operations suite, 7B fell from 17 to 13 first attempts and 16 after correction. Most of its wrong answers added an ID or name column that the question did not request, joined on `devices.device_id`, which does not exist, or miscounted parentheses in a calculation.

| Held-out outcome | 3B original | 3B corrected | 7B original | 7B corrected |
| --- | ---: | ---: | ---: | ---: |
| Wrong rows | 13 | 9 | 10 | 10 |
| Execution errors | 15 | 5 | 8 | 2 |
| Unsupported questions handled | 10 / 12 | 10 / 12 | 12 / 12 | 12 / 12 |
| Median seconds per model question | 3.6 | 4.1 | 7.4 | 6.5 |

Most of the gain comes from fewer execution errors. Wrong rows on 7B did not decrease, and those queries look successful to a user. For example, `midnight_single_sample` asks for samples at exactly 00:00 and the revised 7B query counted the whole day, returning 144 instead of 6. In the development suite, 7B also answered an unsupported question about how long a switch was offline. Keep reviewing the SQL before relying on an answer.

The held-out results exposed a misleading correction hint, which was then fixed. For a join on `devices.device_id` it now points to `devices.id`. [Replaying the recorded corrections](network-prompt/correction-replay.json) fixed three 7B answers and broke none, for 53 of 63 and 31 of 35. The 3B requests did not change. Those questions had already been inspected, so treat 53 as a regression check rather than a held-out score.

These are small synthetic suites written by the same project, and all fixtures were read before the prompt was changed. Two builds of the same server differed by one answer on identical prompts, so ignore single-question differences. Timing came from a shared four-core machine. Neither result predicts accuracy on another model or a real network.

Full reports: [3B original](network-prompt/original-3b.json), [3B revised](network-prompt/revised-3b.json), [7B original](network-prompt/original-7b.json) and [7B revised](network-prompt/revised-7b.json). Each includes model digests, server settings, prompt hashes and every generated query.

## Reproduce

Run from the repository root with Python 3.12 and dependencies from `requirements.txt`. The first two commands need no model service. Asset files are pinned by revision and SHA-256 in [assets.py](../network_sql/assets.py). The dataset and model weights stay outside Git.

```sh
python -m network_sql.assets embeddings spider
python -m network_sql.benchmark_retrieval
```

For the execution sample, download [spider_data.zip](https://huggingface.co/datasets/HAL-9001/spider-databases/blob/main/spider_data.zip) to `sources/spider_data.zip`. The scorer verifies the archive digest, then reads only the selected SQLite files. Use llama.cpp b13559 with either [Qwen 0.5B](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/blob/ebb2015119c907b064c512bf053e945850b5875f/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf) or [Qwen 1.5B](https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/blob/f86cb2c1fa58255f8052cc32aeede1b7482d4361/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf). The larger file has SHA-256 digest `cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046`. To compare the models, run both terminals once per model. Save the first reports elsewhere before repeating with `0.5b` replaced by `1.5b` in the filename, alias and model environment variable.

Start the model in one terminal.

```sh
llama-server -m sources/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf --host 127.0.0.1 --port 19091 --threads 2 -c 2048 -np 1 --temp 0 --seed 42 --n-predict 220 --alias qwen2.5-coder-0.5b-instruct
```

In a second terminal run the benchmark with a clean environment, omitting custom glossary and table filters. The two model commands can make up to 80 and 9 requests respectively. A remote provider may charge for them.

```sh
export LLM_BASE_URL=http://127.0.0.1:19091/v1
export LLM_MODEL=qwen2.5-coder-0.5b-instruct
python -m network_sql.benchmark_sql sources/spider_data.zip --repair
python evaluate_model.py --cases network_sql/fixtures/challenge_cases.json --report data/qwen-challenge.json
```

The last command returns a nonzero status when a challenge case fails. Reports go to `data/`. The checked-in results include additional runtime settings. Hardware and inference versions can affect outputs and timing.
