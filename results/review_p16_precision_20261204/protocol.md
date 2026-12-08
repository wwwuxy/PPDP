# Posit16 weight-only precision comparison

Use the local GPT-2 and Qwen3-0.6B checkpoints and the same WikiText-2 test text for all formats. Choose evenly spaced, disjoint 256-token windows for GPT-2 and 128-token windows for Qwen3. Freeze the token windows within a model across the four arms.

Round each unique two-dimensional parameter tensor from the same loaded FP32 values to FP32, FP16, BF16, or Posit16 with `es=2`. Include tied embeddings once. Keep all other parameters fixed. Decode the quantized weights to FP32 and execute the same FP32 forward graph in every arm. No calibration, scaling, activation quantization, retraining, or loss scaling is used.

The Posit16 encoder uses the virtual 17-bit U1 thresholds, ties to even, and a minpos floor for finite nonzero magnitudes. Check adjacent representables and halfway decisions over all positive thresholds before evaluating a checkpoint.

Compare pooled token NLL and perplexity, top-1 agreement with the FP32 arm, top-1 next-token accuracy, and mean KL of the FP32 output distribution against each arm. Compute the pooled metrics from the same per-window token counts. Report weight NRMSE against the loaded FP32 checkpoint and the checkpoint's original tensor dtypes. Treat the results as descriptive for these fixed samples and weights.

The floating-point forward path measures the effect of weight precision. Sixteen-bit encoding implies two bytes per packed value and does not enter the measured precision metrics.
