# M3 report

Measured on the reference PC (Ryzen 7 5800X, RTX 3070 8 GB) on 2026-11-27. The model that ran is Qwen2.5-7B-Instruct Q4_K_M, llama.cpp via llama-cpp-python 0.3.36, context 8192, every layer on the GPU, temperature 0, seed 7. Llama 3.1 8B is wired and selectable. It was not scored. Its file is 4,920,739,232 bytes and was not downloaded.

## Haven, 24 rounds

The cache is the 720p Haven analysis copied to a temp folder, so the real library was not written. Prompt version `comms-2`. All 24 rounds returned a score.

| | |
|---|---|
| Load | 4.0 s |
| Model time | 240.2 s |
| Wall time | 245.8 s |
| Rounds per minute | 5.9 |
| Completion tokens | 10,444, about 43.5 tokens/s |
| Prompt tokens | 54,295 |
| Peak VRAM over baseline | 5,394 MiB |
| Free VRAM at start | 6,069 MiB |

Average score 47.7. The round scores were 30, 45, 40, 45, 45, 70, 45, 70, 55, 35, 40, 75, 25, 60, 70, 65, 75, 35, 25, 40, 20, 60, 55, 20. Nothing failed and nothing was silent.

Issue types the checker kept: vague call 40, toxic 26, no plan 5, late call 5, info overload 1. Overlap, silence, wrong callout and dead-player chatter were not kept. The checker dropped 19 items the timestamps could not support (a silence or an overlap the lines did not show), 22 that repeated the same advice, 12 that pointed at the wrong line but still quoted a real one, and 1 whose quote was not in the round.

The quotes are real lines. The types are not trustworthy yet. Vague and toxic dominate, including on lines that are apologies or short calls. That is the model, and the report should not be read as a coaching grade of that scrim.

The two Qwen 7B files are 3,993,201,344 and 689,872,288 bytes, 4,683,073,632 together. The Qwen 3B file is 2,104,932,768 bytes. It was not run.

## Synthetic issues

`pango-sidecar eval comms --repeats 3` builds 10 short Haven rounds, nine with one planted problem and one clean round, and scores each three times. A hit has to be the planted type and a quote taken from the planted words. Pooled over the 30 answers: precision 0.273, recall 0.333.

| Type | Precision | Recall |
|---|---|---|
| Vague call | 0.75 | 1.00 |
| Talking over | 0.50 | 1.00 |
| Toxic | 1.00 | 1.00 |
| Late call | none kept | 0 |
| Wrong callout | none kept | 0 |
| No plan | 0 | 0 |
| Silence | 0 | 0 |
| Too much talk | 0 | 0 |
| Dead player | none kept | 0 |

Nine of the ten cases gave the same score on all three runs. The wrong-callout case scored 40, then 75, then 75, so the largest spread is 35. Greedy decoding is stable on the easy cases and not stable on that one.

What the misses look like. "two Hookah" was called vague, then too much talk, never a wrong callout. "yeah" / "ok" with no plan was scored 10 and the no-plan item was dropped. The long ramble was called no plan and a silence. "I'm dead, what are you eating" over another player was called a silence and an overlap, not dead-player chatter. The silence case was labelled a silence every time, but the quote was the line before the gap, so the strict check counts it as a miss. The clean round ("default mid" and "two A Long, one lit for 80") was given a no-plan issue every time, score 50.

No synthetic quote was rejected for not being in the round. The checker is doing that job. The model is picking the wrong type, and it invents a problem on a clean round.

## Decode and round regression

Same Haven and Sunset files as M2, rescanned after presentation timestamps. Round count, round numbers and winners matched the previous cache on all four files (24 rounds each). Sunset boundaries moved by at most 500 ms. Haven moved by at most 1,000 ms, and one boundary on each Haven file moved by more than 500 ms. Haven 720p had one frame with no presentation time. The other three files had none.

A 600-frame read of the top bar, in times realtime:

| | Software | CUDA | D3D11VA |
|---|---|---|---|
| Haven 720p | 32.2× | 18.0× | 18.5× |
| Haven 1080p | 17.2× | 13.1× | 11.2× |

Software decode is faster, because the frames have to come back to system memory for the HUD. Full-file scans of the four VODs at the software path were 32.0×, 13.7×, 29.5× and 13.6× realtime (Haven 720, Haven 1080, Sunset 720, Sunset 1080).

## What this does not measure

Llama was not compared. The 3B models were not compared. One scrim is not a test set.
