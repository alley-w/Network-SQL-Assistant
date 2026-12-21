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

## SQL execution on a small local model

We used Qwen2.5-Coder-0.5B-Instruct Q4_K_M on CPU. The sample contains two eligible validation questions per database, using seed 42, sorted database IDs and shuffled validation rows within each database. Eligible references run under the app's SQLite restrictions and return 1–100 rows. The scorer compares rows as multisets, including duplicates, unless the reference has a top-level ORDER BY. It then requires the same order. Column position matters and column labels are ignored.

- **21 of 40** matched on the first attempt. Median model time including corrections was 2.58 seconds per question on this machine.
- **21 of 40** matched after one optional correction. There were 52 calls in total. Nine of the 12 corrections repeated the same SQL. One changed an execution error into a runnable but incorrect query.
- The final 19 misses comprised 11 execution errors and 8 incorrect results. This is a small diagnostic sample with eligibility filtering. It is not an official Spider score or a production accuracy estimate.
- On the separate [network challenge](qwen-challenge.json), the application resolved one missing-date clarification. The model missed the other eight cases, including both unsupported network metrics. This small model is useful for testing the integration but unreliable for unattended analysis.

## Reproduce

Run from the repository root with Python 3.12 and dependencies from `requirements.txt`. The first two commands need no model service. Asset files are pinned by revision and SHA-256 in [assets.py](../network_sql/assets.py). The dataset and model weights stay outside Git.

```sh
python -m network_sql.assets embeddings spider
python -m network_sql.benchmark_retrieval
```

For the execution sample, download [spider_data.zip](https://huggingface.co/datasets/HAL-9001/spider-databases/blob/main/spider_data.zip) to `sources/spider_data.zip`. The scorer verifies the archive digest, then reads only the selected SQLite files. Use the [Qwen GGUF file](https://huggingface.co/Qwen/Qwen2.5-Coder-0.5B-Instruct-GGUF/blob/ebb2015119c907b064c512bf053e945850b5875f/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf) and llama.cpp b13559 to reproduce the recorded setup. In one terminal, run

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
