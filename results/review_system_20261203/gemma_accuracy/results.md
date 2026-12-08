# Gemma 3 1B precision interventions

The six formats replace the first decoder layer's full MLP down projection, with 1,152 outputs and reduction length 6,912. Its binary32 outputs feed the rest of the FP32 model. Every format uses the same labels within each task. The unmodified Gemma forward is a separate framework control. [Next-token protocol](protocol.md)

## Next-token prediction

| Arithmetic in the selected projection | Pooled perplexity | Correct top-1 out of 1,520 | Top-1 changes vs ordered FP32 |
|---|---:|---:|---:|
| FP32 | 280.83267 | 322 | 0 |
| BF16 | 280.61234 | 322 | 4 |
| FP16 | 280.85212 | 322 | 0 |
| FP8 E5M2 | 289.01230 | 321 | 225 |
| INT8 | 313.60148 | 324 | 462 |
| Posit32/es2 | 280.83165 | 322 | 0 |

Posit32 preserves every ordered-FP32 top-1 prediction in this sample, including 166 correct in WikiText-2 and 156 in Tiny Shakespeare. INT8 has two additional correct predictions and a higher pooled perplexity. These metrics describe different aspects of the prediction distribution. The two models use their own tokenizers, so their pooled perplexities pertain to their respective token streams. The verifier checked 9,120 format rows, 1,520 framework-control rows, 115 aggregates, 14 sampled logits and 54 projection dots. [Token results](down_proj-tokens.csv) · [Summary](down_proj-summary.csv) · [Verification](verification.json)

## Four-option continuation task

| Arithmetic in the selected projection | Correct out of 48 | Prediction changes vs ordered FP32 | Choice NLL |
|---|---:|---:|---:|
| FP32 | 12 | 0 | 1.9612875 |
| BF16 | 12 | 0 | 1.9614359 |
| FP16 | 12 | 0 | 1.9613238 |
| FP8 E5M2 | 9 | 9 | 2.0172754 |
| INT8 | 10 | 12 | 1.9972294 |
| Posit32/es2 | 12 | 0 | 1.9612913 |

The sampled MMLU extract contributes 12 items each from astronomy, conceptual physics, formal logic and high-school geography. A fixed prompt is shared by all runs. Each answer score is the continuation log probability of its option letter. Choice NLL normalizes over those four scores. The unmodified framework also scores 12 out of 48. The experiment measures paired prediction sensitivity on the selected examples. The audit verifies all 288 format and 48 framework predictions, 35 subject or pooled aggregates, and 56 candidate log probabilities from saved full-vocabulary logits. [Multiple-choice protocol](mmlu-protocol.md) · [Input indices and tokens](mmlu-inputs.json) · [Summary](mmlu-summary.csv) · [Verification](mmlu-verification.json)

## Reproduction

Run from the DFPVU project root with the local pinned model and earlier verified precision kernel.

```sh
export PYTHONPATH=results/review_supplement_20261202/local/python-packages
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 TOKENIZERS_PARALLELISM=false
export OMP_NUM_THREADS=6 MKL_NUM_THREADS=6 OPENBLAS_NUM_THREADS=6
python3 -B -u results/review_system_20261203/gemma_accuracy/run.py
python3 -B -u results/review_system_20261203/gemma_accuracy/verify.py
python3 -B -u results/review_system_20261203/gemma_accuracy/run_mmlu.py
python3 -B -u results/review_system_20261203/gemma_accuracy/verify_mmlu.py
```
